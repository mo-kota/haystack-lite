"""Front-end application + directory service (Machine A)."""
import json
import os
import time
import uuid

import redis
import requests
from flask import Flask, request, jsonify, abort, Response
from pymongo import MongoClient, DESCENDING

STORAGE_URL = os.environ["STORAGE_URL"]          # e.g. http://192.168.1.20:5001
META_TTL = int(os.environ.get("META_TTL", "300"))
ALLOWED = {"image/jpeg", "image/png", "image/gif", "image/webp"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024

mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://mongo:27017"), serverSelectionTimeoutMS=3000)
photos = mongo["haystack"]["photos"]
photos.create_index([("uploaded_at", DESCENDING)])
cache = redis.Redis(host=os.environ.get("REDIS_HOST", "meta-cache"), port=6379)


def _storage(method, path, **kw):
    try:
        return requests.request(method, f"{STORAGE_URL}{path}", timeout=10, **kw)
    except requests.RequestException:
        abort(502, "storage node unreachable")


@app.post("/upload")
def upload():
    f = request.files.get("file")
    if not f:
        abort(400, "missing 'file' field")
    if f.mimetype not in ALLOWED:
        abort(415, "only jpeg/png/gif/webp allowed")
    data = f.read()
    photo_id = uuid.uuid4().hex

    # 1) write bytes to the storage node first
    r = _storage("PUT", f"/photos/{photo_id}", data=data, headers={"Content-Type": f.mimetype})
    if r.status_code != 201:
        abort(502, "storage write failed")

    # 2) then record metadata; if that fails, compensate by deleting the bytes
    meta = {"_id": photo_id, "filename": f.filename, "content_type": f.mimetype,
            "size": len(data), "uploaded_at": time.time()}
    try:
        photos.insert_one(meta)
    except Exception:
        _storage("DELETE", f"/photos/{photo_id}")
        abort(503, "directory unavailable, upload rolled back")
    return jsonify(id=photo_id, ref=f"/store/{photo_id}"), 201


def _meta(photo_id):
    """Cache-aside lookup. Returns (meta, 'HIT'|'MISS')."""
    key = f"meta:{photo_id}"
    try:
        hit = cache.get(key)
        if hit:
            return json.loads(hit), "HIT"
    except redis.RedisError:
        pass
    doc = photos.find_one({"_id": photo_id})
    if not doc:
        abort(404)
    doc["id"] = doc.pop("_id")
    try:
        cache.setex(key, META_TTL, json.dumps(doc))
    except redis.RedisError:
        pass
    return doc, "MISS"


@app.get("/photos/<photo_id>")
def get_photo_ref(photo_id):
    """Like Haystack's webserver: return a *reference*; the client then fetches the bytes."""
    meta, state = _meta(photo_id)
    meta["ref"] = f"/store/{photo_id}"
    return jsonify(meta), 200, {"X-Cache": state}


@app.get("/photos")
def list_photos():
    docs = photos.find({}, {"_id": 1}).sort("uploaded_at", DESCENDING).limit(50)
    return jsonify(ids=[d["_id"] for d in docs])


@app.delete("/photos/<photo_id>")
def delete_photo(photo_id):
    if photos.delete_one({"_id": photo_id}).deleted_count == 0:
        abort(404)
    try:
        cache.delete(f"meta:{photo_id}")
    except redis.RedisError:
        pass
    _storage("DELETE", f"/photos/{photo_id}")
    return "", 204


@app.get("/health")
def health():
    return jsonify(status="ok")


PAGE = """<!doctype html><meta charset=utf-8><title>Haystack-lite</title>
<body style="font-family:sans-serif;max-width:900px;margin:2rem auto">
<h2>Haystack-lite photo store</h2>
<input type=file id=f accept="image/*"> <button onclick=up()>Upload</button> <span id=msg></span>
<div id=g style="display:flex;flex-wrap:wrap;gap:8px;margin-top:1rem"></div>
<script>
async function load(){
  const g=document.getElementById('g'); g.innerHTML='';
  const {ids}=await (await fetch('/photos')).json();
  for(const id of ids){
    const m=await (await fetch('/photos/'+id)).json();   // step 1: get reference
    const i=document.createElement('img'); i.src=m.ref; i.style.height='140px'; i.title=m.filename; // step 2: fetch bytes
    g.appendChild(i);
  }
}
async function up(){
  const fd=new FormData(); fd.append('file',document.getElementById('f').files[0]);
  const r=await fetch('/upload',{method:'POST',body:fd});
  document.getElementById('msg').textContent=r.ok?'uploaded':'error '+r.status; load();
}
load();
</script></body>"""


@app.get("/")
def index():
    return Response(PAGE, mimetype="text/html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
