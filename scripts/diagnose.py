"""Desktop-only check without reading conversations or credentials."""
import http.client
import json


def get(client, path):
    client.request("GET", path)
    response = client.getresponse()
    if response.status != 200:
        raise ValueError("status")
    return json.loads(response.read())


def main():
    pc = http.client.HTTPConnection("127.0.0.1", 9144, timeout=5)
    try:
        if get(pc, "/health") != {"service": "personal-assistant-p0", "desktop": True}:
            raise ValueError("health")
        info = get(pc, "/v1/capabilities")
        if info.get("mode") != "desktop" or "chat.send" not in {x["name"] for x in info["actions"]}:
            raise ValueError("capabilities")
        print("电脑端正常   http://127.0.0.1:9144/")
        print("已注册能力", len(info["actions"]), "项。仅限本机使用。本次未调用 GPT。")
        return 0
    except (ValueError, KeyError, OSError, http.client.HTTPException):
        print("电脑端服务未就绪，请重启个人助手。")
        return 1
    finally:
        pc.close()


if __name__ == "__main__":
    raise SystemExit(main())
