"""Autorização OAuth para aplicativo de computador e envio retomável. Somente peças aprovadas entram na fila."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

import server as studio
import weekly

API="https://www.googleapis.com/youtube/v3"
UPLOAD="https://www.googleapis.com/upload/youtube/v3"
TOKEN_URL="https://oauth2.googleapis.com/token"
SCOPE="https://www.googleapis.com/auth/"
CHUNK=8*1024*1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


class GoogleError(Exception):
    def __init__(self,status,reason):
        self.status=status
        super().__init__(reason)


def http(url,method="GET",body=None,headers=None):
    request=Request(url,data=body,headers=headers or {},method=method)
    try:
        with build_opener(NoRedirect()).open(request,timeout=45) as r:
            return r.status,r.headers,r.read()
    except HTTPError as exc:
        if exc.code==308:
            return 308,exc.headers,b""
        try:
            payload=json.load(exc)
            error=payload.get("error",{})
            msg=error.get("message") if isinstance(error,dict) else payload.get("error_description")
        except (ValueError,TypeError):
            msg=""
        raise GoogleError(exc.code,msg or f"Google retornou HTTP {exc.code}.") from exc
    except (URLError,TimeoutError,OSError) as exc:
        raise GoogleError(503,"Conexão com o Google interrompida.") from exc


def settings(db,key,value=None):
    if value is not None:
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",(key,json.dumps(value)))
    row=db.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()
    return json.loads(row[0]) if row else {}


def begin(data,port):
    ident=int(data["channel"])
    with studio.database() as db:
        channel=db.execute("SELECT id FROM channels WHERE id=?",(ident,)).fetchone()
        if not channel:
            raise studio.Problem("Canal inexistente.")
        client=data.get("client",{}).get("installed") or settings(db,"youtube_client")
        if not client.get("client_id","").endswith(".apps.googleusercontent.com") or not client.get("client_secret"):
            raise studio.Problem("Selecione o JSON de um cliente OAuth do tipo aplicativo para computador.")
        settings(db,"youtube_client",{k:client[k] for k in ("client_id","client_secret")})
        state=secrets.token_urlsafe(32)
        verifier=secrets.token_urlsafe(64)
        redirect=f"http://127.0.0.1:{port}/oauth/youtube/callback"
        settings(db,"oauth_state_"+state,{"verifier":verifier,"redirect":redirect,"channel":ident,"expires":time.time()+600})
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    scopes=["youtube.force-ssl","yt-analytics.readonly"]
    if data.get("revenue"):
        scopes.append("yt-analytics-monetary.readonly")
    return {"url":"https://accounts.google.com/o/oauth2/v2/auth?"+urlencode({
        "client_id":client["client_id"],"redirect_uri":redirect,"scope":" ".join(SCOPE+s for s in scopes),
        "response_type":"code","access_type":"offline","prompt":"consent select_account","state":state,
        "code_challenge":challenge,"code_challenge_method":"S256"})}


def token_request(fields):
    return json.loads(http(TOKEN_URL,"POST",urlencode(fields).encode(),
        {"Content-Type":"application/x-www-form-urlencoded"})[2])


def google(token,url,method="GET",body=None):
    result=http(url,method,json.dumps(body).encode() if body is not None else None,
                {"Authorization":"Bearer "+token,"Content-Type":"application/json"})[2]
    return json.loads(result) if result else {}


def callback(path):
    params=parse_qs(urlsplit(path).query)
    key="oauth_state_"+params.get("state",[""])[0]
    with studio.database() as db:
        session=settings(db,key)
        db.execute("DELETE FROM settings WHERE key=?",(key,))
        client=settings(db,"youtube_client")
    if session.get("expires",0)<time.time() or not params.get("code"):
        raise studio.Problem("Autorização cancelada ou expirada. Volte ao painel.")
    try:
        grant=token_request({**client,"grant_type":"authorization_code","code":params["code"][0],
                             "redirect_uri":session["redirect"],"code_verifier":session["verifier"]})
        channels=google(grant["access_token"],API+"/channels?part=snippet&mine=true")["items"]
    except GoogleError as exc:
        raise studio.Problem(str(exc),502) from exc
    if len(channels)!=1 or not grant.get("refresh_token"):
        raise studio.Problem("Selecione exatamente um canal e conceda acesso offline.")
    dest=channels[0]["id"]
    ident=session["channel"]
    with studio.database() as db:
        old=db.execute("SELECT destination FROM channels WHERE id=?",(ident,)).fetchone()[0]
        if old and old!=dest:
            raise studio.Problem("A conta selecionada pertence a outro canal. Crie um perfil separado.")
        settings(db,"youtube_auth_"+str(ident),{"refresh":grant["refresh_token"],"client":client,
            "scope":grant.get("scope",""),"token":grant["access_token"],"expires":time.time()+grant["expires_in"]})
        db.execute("UPDATE channels SET destination=?,destination_name=? WHERE id=?",(dest,channels[0]["snippet"]["title"],ident))


def access(ident):
    key="youtube_auth_"+str(ident)
    with studio.database() as db:
        grant=settings(db,key)
    if not grant.get("refresh"):
        raise GoogleError(401,"Conecte a conta do canal no painel.")
    if grant.get("expires",0)>time.time()+90:
        return grant["token"]
    result=token_request({**grant["client"],"refresh_token":grant["refresh"],"grant_type":"refresh_token"})
    grant.update(token=result["access_token"],expires=time.time()+result["expires_in"])
    with studio.database() as db:
        settings(db,key,grant)
    return grant["token"]


def change(row,**values):
    with studio.database() as db:
        db.execute("UPDATE pieces SET "+",".join(k+"=?" for k in values)+" WHERE package=? AND kind=?",
                   (*values.values(),row["package"],row["kind"]))


def request_session(row,proof,token,size):
    body={"snippet":{"title":proof["title"],"description":proof["description"],"categoryId":"24","tags":[proof["uploadTag"]]},
          "status":{"privacyStatus":"private","selfDeclaredMadeForKids":proof["kids"]}}
    _,headers,_=http(UPLOAD+"/videos?uploadType=resumable&part=snippet,status","POST",json.dumps(body).encode(),
        {"Authorization":"Bearer "+token,"Content-Type":"application/json; charset=utf-8",
         "X-Upload-Content-Type":"video/mp4","X-Upload-Content-Length":str(size)})
    session=headers["Location"]
    if urlsplit(session).scheme!="https" or not (urlsplit(session).hostname or "").endswith(".googleapis.com"):
        raise GoogleError(400,"O endereço de envio recebido é inválido.")
    change(row,session=session,status="uploading")
    return session


def recover_remote(token,proof):
    channel=google(token,API+"/channels?part=contentDetails&mine=true")["items"][0]
    playlist=channel["contentDetails"]["relatedPlaylists"]["uploads"]
    entries=google(token,API+"/playlistItems?"+urlencode({"part":"contentDetails","playlistId":playlist,"maxResults":50}))
    ids=",".join(x["contentDetails"]["videoId"] for x in entries["items"])
    if ids:
        videos=google(token,API+"/videos?"+urlencode({"part":"snippet","id":ids}))
        matches=[v["id"] for v in videos["items"] if v["snippet"]["channelId"]==proof["channel"]
                 and proof["uploadTag"] in v["snippet"].get("tags",[])]
        if len(matches)==1:
            return matches[0]
    raise GoogleError(409,"O último trecho foi enviado, mas o ID ainda não foi confirmado. Confira no Studio e retome a consulta.")


def upload(row,proof,token,file):
    size=file.stat().st_size
    session=row["session"] or request_session(row,proof,token,size)
    headers={"Authorization":"Bearer "+token,"Content-Type":"video/mp4"}
    try:
        status,reply,body=http(session,"PUT",b"",{**headers,"Content-Range":f"bytes */{size}"})
    except GoogleError as exc:
        if exc.status not in (404,410) or not row["session"]:
            raise
        if row["final_attempt"]:
            return recover_remote(token,proof)
        change(row,session="",retry_at=0)
        return ""
    if status in (200,201):
        return json.loads(body)["id"]
    if status!=308:
        raise GoogleError(409,"Estado do envio desconhecido.")
    match=re.fullmatch(r"bytes=0-(\d+)",reply.get("Range",""))
    start=int(match[1])+1 if match else 0
    if start>=size:
        raise GoogleError(409,"Confirme o ID do vídeo no Studio antes de retomar.")
    with file.open("rb") as stream:
        stream.seek(start)
        data=stream.read(CHUNK)
    if start+len(data)==size:
        change(row,final_attempt=1)
    status,_,body=http(session,"PUT",data,{**headers,"Content-Range":f"bytes {start}-{start+len(data)-1}/{size}"})
    if status in (200,201):
        return json.loads(body)["id"]
    if status!=308:
        raise GoogleError(409,"Resposta inesperada do envio.")
    return ""


def send_captions(token,remote,path):
    """Envia a legenda em português uma única vez. Falhar aqui não impede a publicação do vídeo."""
    if not path.exists():
        return
    try:
        found=google(token,API+"/captions?"+urlencode({"part":"snippet","videoId":remote})).get("items",[])
        if any(c["snippet"].get("name")=="Português (Corte)" for c in found):
            return
        boundary="corte"+secrets.token_hex(8)
        meta=json.dumps({"snippet":{"videoId":remote,"language":"pt-BR","name":"Português (Corte)","isDraft":False}})
        CRLF="\r\n"
        body=(f"--{boundary}{CRLF}Content-Type: application/json; charset=UTF-8{CRLF}{CRLF}{meta}{CRLF}"
              f"--{boundary}{CRLF}Content-Type: application/octet-stream{CRLF}{CRLF}").encode()+path.read_bytes()+f"{CRLF}--{boundary}--".encode()
        http(UPLOAD+"/captions?"+urlencode({"part":"snippet","uploadType":"multipart"}),"POST",body,
             {"Authorization":"Bearer "+token,"Content-Type":"multipart/related; boundary="+boundary})
    except GoogleError as exc:
        print("Legenda não enviada:",str(exc)[:200],flush=True)


def verify_target(token,destination):
    ids=google(token,API+"/channels?part=id&mine=true").get("items",[])
    if [item["id"] for item in ids]!=[destination]:
        raise GoogleError(409,"O canal autorizado difere do destino aprovado.")


def transmit(row):
    proof=json.loads(row["approval"])
    if not all(proof[k]==row[k] for k in ("title","description","slot","version","hash")) or proof["channel"]!=row["destination"]:
        raise GoogleError(409,"A aprovação deixou de corresponder à peça ou ao canal.")
    token=access(row["channel"])
    verify_target(token,proof["channel"])
    folder=weekly.directory(row["package"],row["version"])
    file=folder/row["media"]
    if not row["remote"]:
        if weekly.fingerprint(file)!=proof["hash"] or (row["kind"]=="episodio" and weekly.fingerprint(folder/"capa.jpg")!=proof.get("coverHash")):
            raise GoogleError(409,"Arquivo alterado após a verificação.")
        remote=upload(row,proof,token,file)
        if remote:
            change(row,remote=remote,status="confirming",error="",retry_at=time.time()+10)
        return
    remote=row["remote"]
    videos=google(token,API+"/videos?"+urlencode({"part":"snippet,status,processingDetails","id":remote}))["items"]
    if len(videos)!=1 or videos[0]["snippet"]["channelId"]!=proof["channel"]:
        raise GoogleError(409,"O vídeo remoto não corresponde à conta.")
    meta=videos[0]["status"]
    snippet=videos[0]["snippet"]
    if meta.get("uploadStatus") in ("rejected","failed","deleted"):
        raise GoogleError(409,"O YouTube recusou o processamento do vídeo.")
    if meta.get("uploadStatus")!="processed":
        change(row,retry_at=time.time()+60)
        return
    if bool(meta.get("selfDeclaredMadeForKids",meta.get("madeForKids")))!=proof["kids"]:
        raise GoogleError(409,"A classificação de público retornada difere da aprovação.")
    if row["status"]=="scheduled" or (proof["mode"]=="schedule" and meta["privacyStatus"]=="public" and datetime.fromisoformat(proof["slot"]).timestamp()<=time.time()):
        if meta["privacyStatus"]!="public" and not meta.get("publishAt"):
            raise GoogleError(409,"O YouTube não confirmou o agendamento. Confira a visibilidade no Studio.")
        change(row,status="published" if meta["privacyStatus"]=="public" else "scheduled",error="",retry_at=time.time()+3600)
        return
    if meta["privacyStatus"]=="private":
        send_captions(token,remote,folder/(row["kind"]+".srt"))
    if row["kind"]=="episodio" and meta["privacyStatus"]=="private":
        if weekly.fingerprint(folder/"capa.jpg")!=proof.get("coverHash"):
            raise GoogleError(409,"Capa alterada após a aprovação.")
        http(UPLOAD+"/thumbnails/set?"+urlencode({"videoId":remote,"uploadType":"media"}),"POST",
             (folder/"capa.jpg").read_bytes(),{"Authorization":"Bearer "+token,"Content-Type":"image/jpeg"})
    if proof["mode"]=="private" and meta["privacyStatus"]=="private" and not meta.get("publishAt"):
        if any(snippet.get(k)!=proof[k] for k in ("title","description")):
            google(token,API+"/videos?part=snippet","PUT",{"id":remote,"snippet":{"title":proof["title"],
                "description":proof["description"],"categoryId":snippet.get("categoryId","24"),"tags":[proof["uploadTag"]]}})
            change(row,status="confirming",retry_at=time.time()+5)
            return
        with studio.database() as db:
            db.execute("UPDATE channels SET private_ok=1 WHERE id=?",(row["channel"],))
        change(row,status="private",session="",error="")
        return
    if proof["mode"]!="schedule" or not row["private_ok"]:
        raise GoogleError(409,"Confira o piloto privado e autorize o agendamento.")
    slot=datetime.fromisoformat(proof["slot"])
    actual=meta.get("publishAt")
    if actual and datetime.fromisoformat(actual.replace("Z","+00:00"))==slot:
        change(row,status="scheduled",session="",retry_at=time.time()+3600,error="")
        return
    if slot.timestamp()<=time.time() and meta["privacyStatus"]=="private" and not actual:
        change(row,status="private",session="",error="O horário passou. Escolha uma nova janela e aprove o agendamento.")
        return
    if slot.timestamp()<=time.time() or meta["privacyStatus"]!="private":
        raise GoogleError(409,"Revise o estado do vídeo e escolha uma janela futura.")
    # A peça privada pode ter recebido novos metadados na aprovação do agendamento.
    google(token,API+"/videos?part=snippet,status","PUT",{"id":remote,"snippet":{
        "title":proof["title"],"description":proof["description"],"categoryId":"24","tags":[proof["uploadTag"]]},
        "status":{"privacyStatus":"private","publishAt":slot.astimezone(timezone.utc).isoformat(),"selfDeclaredMadeForKids":proof["kids"]}})
    change(row,status="confirming",retry_at=time.time()+5)


def resume(ident,data):
    with studio.database() as db:
        row=db.execute("SELECT * FROM pieces WHERE package=? AND kind=?",(ident,data["kind"])).fetchone()
        if not row or not row["error"] or not row["approval"]:
            raise studio.Problem("Não há envio pendente.")
        db.execute("UPDATE pieces SET status='confirming',retry_at=0,error='' WHERE package=? AND kind=?",(ident,data["kind"]))
    return {}


def analytics(row):
    now=datetime.now(timezone.utc)
    published=datetime.fromisoformat(row["slot"]).astimezone(timezone.utc)
    metrics=json.loads(row["metrics"])
    window=next((n for n in (7,28) if str(n) not in metrics and (now-published).days>=n+2),None)
    if not window:
        change(row,retry_at=time.time()+86400)
        return
    token=access(row["channel"])
    end=(published+timedelta(days=window-1)).date().isoformat()
    query={"ids":"channel=="+row["destination"],"startDate":published.date().isoformat(),
           "endDate":end,"filters":"video=="+row["remote"]}
    def report(**fields):
        return google(token,"https://youtubeanalytics.googleapis.com/v2/reports?"+urlencode({**query,**fields})).get("rows",[])
    aggregate=report(metrics="views,estimatedMinutesWatched,averageViewDuration")
    retention=report(dimensions="elapsedVideoTimeRatio",metrics="audienceWatchRatio")
    with studio.database() as db:
        grant=settings(db,"youtube_auth_"+str(row["channel"]))
    revenue=None
    if "yt-analytics-monetary.readonly" in grant.get("scope",""):
        money=report(metrics="estimatedRevenue",currency="BRL")
        revenue=money[0][0] if money else None
    metrics[str(window)]={"totals":aggregate,"retention":retention,"revenueBRL":revenue,"asOf":end}
    change(row,metrics=json.dumps(metrics),retry_at=time.time()+86400)


def tick():
    with studio.database() as db:
        row=db.execute("""SELECT x.*,p.channel,c.destination,c.private_ok FROM pieces x JOIN packages p ON p.id=x.package
            JOIN channels c ON c.id=p.channel WHERE x.status IN ('approved','uploading','confirming','scheduled','published')
            AND x.retry_at<=? ORDER BY x.retry_at,x.package,x.kind LIMIT 1""",(time.time(),)).fetchone()
        if not row:
            return
        if row["status"]=="approved":
            db.execute("UPDATE pieces SET status='uploading' WHERE package=? AND kind=?",(row["package"],row["kind"]))
    try:
        if row["status"]=="published":
            analytics(row)
        else:
            transmit(row)
    except (GoogleError,OSError,KeyError,ValueError) as exc:
        retry=isinstance(exc,GoogleError) and exc.status in (429,500,502,503,504)
        if retry or row["status"]=="published":
            change(row,error=str(exc)[:350],retry_at=time.time()+(120 if retry else 86400))
        else:
            change(row,status="upload_error",error=str(exc)[:350])

