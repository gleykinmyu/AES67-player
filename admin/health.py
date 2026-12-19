import urllib.request
with urllib.request.urlopen('http://127.0.0.1:8067/',timeout=2) as r:
    assert r.status==200
