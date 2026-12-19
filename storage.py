"""Photo storage service (Machine B): disk store + in-memory Redis photo cache."""
import os
import redis
from flask import Flask, request, Response, abort, jsonify

DATA_DIR = os.environ.get("DATA_DIR", "/data")
CACHE_TTL = int(os.environ.get("CACHE_TTL", "600"))
MAX_CACHEABLE = int(os.environ.get("MAX_CACHEABLE", str(2 * 1024 * 1024)))  # 2 MB

app = Flask(__name__)
cache = redis.Redis(host=os.environ.get("REDIS_HOST", "photo-cache"), port=6379)
os.makedirs(DATA_DIR, exist_ok=True)


def _safe(photo_id: str) -> str:
    if not photo_id.replace("-", "").isalnum():
        abort(400, "bad id")
    return photo_id


def _paths(photo_id):
    base = os.path.join(DATA_DIR, _safe(photo_id))
    return base + ".bin", base + ".ct"


@app.put("/photos/<photo_id>")
def put_photo(photo_id):
    data = request.get_data()
    if not data:
        abort(400, "empty body")
    ct = request.headers.get("Content-Type", "application/octet-stream")
    bin_path, ct_path = _paths(photo_id)
    with open(bin_path, "wb") as f:
        f.write(data)
    with open(ct_path, "w") as f:
        f.write(ct)
    cache.delete(f"photo:{photo_id}", f"photo-ct:{photo_id}")  # invalidate stale entry
    return jsonify(id=photo_id, size=len(data)), 201


@app.get("/photos/<photo_id>")
def get_photo(photo_id):
    _safe(photo_id)
    try:
        data, ct = cache.get(f"photo:{photo_id}"), cache.get(f"photo-ct:{photo_id}")
    except redis.RedisError:
        data = ct = None  # cache down -> fall back to disk
    if data and ct:
        return Response(data, mimetype=ct.decode(), headers={"X-Cache": "HIT"})

    bin_path, ct_path = _paths(photo_id)
    if not os.path.exists(bin_path):
        abort(404)
    with open(bin_path, "rb") as f:
        data = f.read()
    with open(ct_path) as f:
        ct = f.read()
    if len(data) <= MAX_CACHEABLE:
        try:
            p = cache.pipeline()
            p.setex(f"photo:{photo_id}", CACHE_TTL, data)
            p.setex(f"photo-ct:{photo_id}", CACHE_TTL, ct)
            p.execute()
        except redis.RedisError:
            pass
    return Response(data, mimetype=ct, headers={"X-Cache": "MISS"})


@app.delete("/photos/<photo_id>")
def delete_photo(photo_id):
    for p in _paths(photo_id):
        if os.path.exists(p):
            os.remove(p)
    cache.delete(f"photo:{photo_id}", f"photo-ct:{photo_id}")
    return "", 204


@app.get("/health")
def health():
    return jsonify(status="ok")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001)
