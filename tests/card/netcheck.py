"""Журнал сети Chrome (--log-net-log) → печатает нарушения, пусто = чисто.

Нарушение: TCP-соединение, отправка UDP, любой адрес AntV (antv, antgroup, weavefox,
alipay, alicdn) или URL-запрос, начатый страницей. Фоновые службы самого Chrome
(обновления, словари, аккаунты) упираются в резолвер MAP * ~NOTFOUND и в сеть не выходят.
"""
import json
import re
import sys

d = json.load(open(sys.argv[1]))
types = {v: k for k, v in d["constants"]["logEventTypes"].items()}
bad = {}
for e in d["events"]:
    t = types.get(e["type"], "")
    p = e.get("params") or {}
    if t in ("TCP_CONNECT", "TCP_CONNECT_ATTEMPT", "UDP_SEND", "UDP_BYTES_SENT", "SOCKET_BYTES_SENT"):
        bad[t + " " + str(p.get("address", ""))] = 1
    url = p.get("url", "")
    if re.match(r"(https?|wss?)://", url):
        if re.search(r"antv|antgroup|weavefox|alipay|alicdn", url):
            bad["AntV " + url[:80]] = 1
        elif t == "URL_REQUEST_START_JOB" and p.get("initiator") != "not an origin":
            bad["страница " + url[:80]] = 1
print("\n".join(sorted(bad)))
