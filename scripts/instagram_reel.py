#!/usr/bin/env python3
"""Publica un vídeo como Reel en la cuenta de Instagram vinculada a la Página.

Usa la Graph API de Meta (Instagram con inicio de sesión de Facebook) y la
subida "resumable": el vídeo se sube desde el disco, no hace falta una URL
pública. Solo usa la biblioteca estándar de Python.

La API de Instagram no programa publicaciones: publica en el momento de la
llamada. Para publicar a las 14:00 y a las 21:30, la tarea diaria tiene que
ejecutar este script a esas horas.

Variables de entorno:
  META_PAGE_TOKEN    Token de la Página vinculada (obligatorio). Necesita los
                     permisos instagram_basic e instagram_content_publish,
                     además de pages_show_list y pages_read_engagement.
  META_PAGE_ID       ID de la Página (para descubrir la cuenta de Instagram).
  META_IG_USER_ID    ID de la cuenta de Instagram (si ya lo sabes).
  GRAPH_API_VERSION  Versión de la Graph API (por defecto v23.0).

Uso:
  # Averiguar el ID de la cuenta de Instagram vinculada a la Página:
  META_PAGE_TOKEN=... python3 scripts/instagram_reel.py --find-ig --page-id 123

  # Publicar un Reel ahora:
  META_PAGE_TOKEN=... python3 scripts/instagram_reel.py video.mp4 \
      --ig-user-id 1784... --caption "¿Sabías que...? #historia #españa"

Requisitos del vídeo: MP4 H.264 + AAC, vertical 9:16, de 3 s a 15 min.
Pie de foto: máximo 2.200 caracteres y 30 hashtags.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from facebook_reel import GRAPH, VERSION, GraphError, _request  # noqa: E402

RUPLOAD = os.environ.get("META_RUPLOAD_BASE", "https://rupload.facebook.com")


def find_ig_user(page_id, page_token):
    res = _request("GET", f"{GRAPH}/{VERSION}/{page_id}",
                   params={"fields": "name,instagram_business_account{id,username}",
                           "access_token": page_token})
    ig = res.get("instagram_business_account")
    if not ig:
        raise GraphError(f"La Página «{res.get('name', page_id)}» no tiene cuenta de "
                         "Instagram profesional vinculada.")
    return ig


def publish_reel(ig_user_id, token, video_path, caption="", share_to_feed=True,
                 timeout=900, every=10):
    size = os.path.getsize(video_path)

    # 1) Crear el contenedor del Reel con subida resumable
    cont = _request("POST", f"{GRAPH}/{VERSION}/{ig_user_id}/media", data={
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": caption,
        "share_to_feed": "true" if share_to_feed else "false",
        "access_token": token,
    })
    cid = cont.get("id")
    if not cid:
        raise GraphError(f"Respuesta inesperada al crear el contenedor: {cont}")
    upload_url = cont.get("uri") or f"{RUPLOAD}/ig-api-upload/{VERSION}/{cid}"
    print(f"[1/4] Contenedor creado, id={cid}")

    # 2) Subir el vídeo
    with open(video_path, "rb") as f:
        payload = f.read()
    up = _request("POST", upload_url, data=payload, headers={
        "Authorization": f"OAuth {token}",
        "offset": "0",
        "file_size": str(size),
        "Content-Type": "application/octet-stream",
    })
    if not up.get("success", True):
        raise GraphError(f"La subida no se confirmó: {up}")
    print(f"[2/4] Vídeo subido ({size / 1e6:.1f} MB)")

    # 3) Esperar a que Instagram lo procese
    deadline = time.time() + timeout
    while True:
        st = _request("GET", f"{GRAPH}/{VERSION}/{cid}",
                      params={"fields": "status_code,status", "access_token": token})
        code = st.get("status_code")
        print(f"[3/4] estado: {code}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise GraphError(f"Instagram rechazó el vídeo: {st.get('status', st)}")
        if time.time() > deadline:
            raise GraphError(f"Sigue procesándose tras {timeout} s; contenedor {cid}")
        time.sleep(every)

    # 4) Publicar
    pub = _request("POST", f"{GRAPH}/{VERSION}/{ig_user_id}/media_publish",
                   data={"creation_id": cid, "access_token": token})
    media_id = pub.get("id")
    if not media_id:
        raise GraphError(f"No se pudo publicar: {pub}")
    link = _request("GET", f"{GRAPH}/{VERSION}/{media_id}",
                    params={"fields": "permalink", "access_token": token}).get("permalink")
    print(f"[4/4] Publicado: {link or media_id}")
    return media_id


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", nargs="?", help="Ruta al .mp4")
    p.add_argument("--caption", default="", help="Pie del Reel (puede incluir hashtags)")
    p.add_argument("--ig-user-id", default=os.environ.get("META_IG_USER_ID"))
    p.add_argument("--page-id", default=os.environ.get("META_PAGE_ID"))
    p.add_argument("--find-ig", action="store_true", help="Mostrar la cuenta de Instagram de la Página")
    p.add_argument("--no-feed", action="store_true", help="No mostrarlo también en el perfil")
    a = p.parse_args(argv)

    tok = os.environ.get("META_PAGE_TOKEN")
    if not tok:
        p.error("Falta META_PAGE_TOKEN")
    try:
        if a.find_ig or not a.ig_user_id:
            if not a.page_id:
                p.error("Falta --ig-user-id, o --page-id para encontrarlo")
            ig = find_ig_user(a.page_id, tok)
            print(f"Instagram: @{ig.get('username')}  id={ig['id']}")
            if a.find_ig:
                return 0
            a.ig_user_id = ig["id"]
        if not a.video:
            p.error("Indica el vídeo a publicar")
        publish_reel(a.ig_user_id, tok, a.video, a.caption, share_to_feed=not a.no_feed)
        return 0
    except GraphError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
