import json
import os
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(ROOT, "deploy_config.json")


def api_request(url, token, method="GET", body=None, content_type=None):
    headers = {"Authorization": f"Token {token}"}
    if content_type:
        headers["Content-Type"] = content_type
    request = Request(url, data=body, headers=headers, method=method)
    with urlopen(request, timeout=60) as response:
        return response.read()


def multipart_file(path):
    boundary = uuid.uuid4().hex
    filename = os.path.basename(path).replace('"', "")
    with open(path, "rb") as source:
        content = source.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="content"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("ascii")
    return boundary, body


def files_to_upload(source_directory):
    backend_name = "app.py" if os.path.exists(os.path.join(ROOT, "app.py")) else "flask_app.py"
    backend_path = os.path.join(ROOT, backend_name)
    template_path = os.path.join(ROOT, "templates", "index.html")
    bot_knowledge_path = os.path.join(ROOT, "bot_knowledge_base.py")
    bot_kb_100k_path = os.path.join(ROOT, "bot_kb_100k.py")
    fad_ai_gateway_path = os.path.join(ROOT, "fad_ai_gateway.py")
    if (not os.path.isfile(backend_path) or not os.path.isfile(template_path)
            or not os.path.isfile(bot_knowledge_path) or not os.path.isfile(bot_kb_100k_path)
            or not os.path.isfile(fad_ai_gateway_path)):
        raise RuntimeError("Не найден полный набор файлов кода для деплоя")
    source = source_directory.rstrip("/")
    parent_directory = os.path.dirname(source)
    files = [
        (backend_path, f"{source}/flask_app.py"),
        (backend_path, f"{parent_directory}/python.py"),
        (template_path, f"{source}/templates/index.html"),
        (bot_knowledge_path, f"{source}/bot_knowledge_base.py"),
        (bot_knowledge_path, f"{parent_directory}/bot_knowledge_base.py"),
        (bot_kb_100k_path, f"{source}/bot_kb_100k.py"),
        (bot_kb_100k_path, f"{parent_directory}/bot_kb_100k.py"),
        (fad_ai_gateway_path, f"{source}/fad_ai_gateway.py"),
        (fad_ai_gateway_path, f"{parent_directory}/fad_ai_gateway.py"),
    ]
    assets_directory = os.path.join(ROOT, "assets", "products")
    if os.path.isdir(assets_directory):
        real_assets_directory = os.path.realpath(assets_directory)
        for filename in sorted(os.listdir(assets_directory)):
            local_path = os.path.join(assets_directory, filename)
            if (not filename.lower().endswith(".jpg") or filename in {".", ".."}
                    or os.path.basename(filename) != filename or ".." in filename
                    or os.path.islink(local_path) or not os.path.isfile(local_path)
                    or os.path.commonpath((real_assets_directory, os.path.realpath(local_path))) != real_assets_directory):
                raise RuntimeError("В assets/products разрешены только обычные JPEG-файлы без подпапок")
            files.append((local_path, f"{source}/assets/products/{filename}"))
    forbidden = ("store_data.json", "deploy_config.json", "id_session_secret.key", "/uploads/", "/backups/", "fad_ai_secrets", ".secret", ".sqlite", ".bin")
    for local_path, remote_path in files:
        relative_local = os.path.relpath(local_path, ROOT).replace(os.sep, "/")
        if any(token in relative_local or token in remote_path for token in forbidden):
            raise RuntimeError("Обнаружен запрещённый файл в списке деплоя")
        if remote_path.startswith(f"{source}/assets/products/"):
            asset_name = remote_path.rsplit("/", 1)[-1]
            if not asset_name.lower().endswith(".jpg") or "/" in asset_name or ".." in asset_name:
                raise RuntimeError("Недопустимый путь файла товара в списке деплоя")
    return files


def main():
    with open(CONFIG_PATH, "r", encoding="utf-8") as config_file:
        config = json.load(config_file)
    username = config["username"]
    token = config["token"]
    requested_domain = config["domain"]
    api_root = f"https://www.pythonanywhere.com/api/v0/user/{quote(username, safe='') }"

    response = api_request(f"{api_root}/webapps/", token)
    webapps = json.loads(response.decode("utf-8"))
    if not isinstance(webapps, list) or not webapps:
        raise RuntimeError("В аккаунте PythonAnywhere не найдено веб-приложений")

    webapp = next(
        (
            item for item in webapps
            if requested_domain in (item.get("domain_name"), item.get("domain"))
        ),
        webapps[0],
    )
    domain_name = webapp.get("domain_name")
    source_directory = webapp.get("source_directory")
    if not domain_name or not source_directory:
        raise RuntimeError("В данных веб-приложения отсутствует domain_name или source_directory")

    for local_path, remote_path in files_to_upload(source_directory):
        if not os.path.exists(local_path):
            relative_path = os.path.relpath(local_path, ROOT).replace(os.sep, "/")
            print(f"Пропущен (не найден): {relative_path}")
            continue
        boundary, body = multipart_file(local_path)
        encoded_remote_path = quote(remote_path, safe="/")
        upload_url = f"{api_root}/files/path{encoded_remote_path}"
        api_request(
            upload_url,
            token,
            method="POST",
            body=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        print(f"Загружен: {remote_path}")

    reload_url = f"{api_root}/webapps/{quote(domain_name, safe='.')}/reload/"
    api_request(reload_url, token, method="POST", body=b"")
    print(f"Готово! Сайт {domain_name} обновлён и перезагружен.")


if __name__ == "__main__":
    try:
        main()
    except (HTTPError, URLError, OSError, KeyError, ValueError, RuntimeError) as error:
        detail = getattr(error, "reason", None) or error
        print(f"Ошибка деплоя: {detail}")
        raise SystemExit(1)
