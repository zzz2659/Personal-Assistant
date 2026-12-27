"""Read selected snippets from the loopback-only desktop. Never send them elsewhere."""
import argparse
import http.client
import json
import sys


def read_library():
    host = "127.0.0.1:9144"
    conn = http.client.HTTPConnection(host, timeout=6)
    try:
        conn.request(
            "POST",
            "/v1/invoke",
            json.dumps({"action": "career.profile", "input": {"op": "list"}}),
            {"Content-Type": "application/json", "Origin": "http://" + host},
        )
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError()
        return json.loads(reply.read())["result"]["rows"]
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        raise SystemExit("无法读取本机求职资料库，请检查个人助手是否已启动并完成更新。") from None
    finally:
        conn.close()


def select(rows, args):
    for row in rows:
        if args.group and row["group"] != args.group:
            continue
        if (
            args.query
            and args.query.casefold() not in (row["title"] + " " + row["text"]).casefold()
        ):
            continue
        if args.title and args.title != row["title"]:
            continue
        if args.limit and len(row["text"]) > args.limit:
            continue
        yield row


def main():
    parser = argparse.ArgumentParser(description="默认只列出标题和长度，指定 --title 或 --text 查看正文。")
    parser.add_argument("--group")
    parser.add_argument("--query")
    parser.add_argument("--title")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args()
    if args.text and not any((args.group, args.query, args.title)):
        parser.error("请指定分类、关键词或标题。")
    items = list(select(read_library(), args))
    if not items:
        print("没有匹配的资料。")
    for row in items:
        status = " · 简历已变更，待复核" if row["stale"] else ""
        print(f'[{row["group"]}] {row["title"]} · {len(row["text"])} 字{status}')
        if args.text or args.title:
            print(row["text"])
            print(f'依据 · {row["source"]} · {row["updated"]}\n')


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
