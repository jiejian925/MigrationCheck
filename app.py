import argparse
import base64
import re
import threading
import webbrowser
from pathlib import Path

from waitress import create_server

from migration_check.reports import report
from migration_check.server import create_app


def main():
    parser = argparse.ArgumentParser(description="Compare data across a database migration.")
    launch = parser.add_mutually_exclusive_group()
    launch.add_argument("--browser", action="store_true", help="Open the local UI in the default browser.")
    launch.add_argument("--serve", action="store_true", help="Serve the local UI without opening a window.")
    reports = parser.add_mutually_exclusive_group()
    reports.add_argument("--smoke-report", type=Path, help="Run the offline file sample and save its Excel report.")
    reports.add_argument("--offline-report", type=Path, help="Check all platform directions locally and save the Excel report.")
    parser.add_argument("--port", type=int, default=0, help="Local port. Defaults to an available port.")
    args = parser.parse_args()
    if args.offline_report:
        from migration_check.offline import validate_all

        results = validate_all()
        args.offline_report.write_bytes(report(results))
        if results["details"]:
            raise SystemExit(1)
        return
    app = create_app()
    if args.smoke_report:
        with app.test_client() as client:
            html = client.get("/").text
            nonce = re.search(r'name="migration-nonce" content="([^"]+)"', html).group(1)
            response = client.post("/compare", data={"mode": "file", "demo": "yes"},
                                   headers={"X-Migration-Nonce": nonce})
            if response.status_code != 200 or response.json["status"] != "Differences found":
                raise RuntimeError("The offline sample did not produce the expected differences.")
            args.smoke_report.write_bytes(base64.b64decode(response.json["report"]))
        return

    server = create_server(app, host="127.0.0.1", port=args.port, max_request_body_size=48 * 1024 * 1024)
    url = f"http://127.0.0.1:{server.effective_port}"
    if not (args.browser or args.serve):
        try:
            import webview
        except ImportError:
            args.browser = True
    if not (args.browser or args.serve):
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            webview.settings["ALLOW_DOWNLOADS"] = True
            webview.create_window("Migration Check", url, width=1120, height=850, min_size=(620, 540))
            webview.start(gui="edgechromium")
            return
        except Exception:
            webbrowser.open(url)
            thread.join()
        finally:
            server.close()
        return
    print(f"Migration Check is running at {url}", flush=True)
    if args.browser:
        webbrowser.open(url)
    try:
        server.run()
    except KeyboardInterrupt:
        server.close()


if __name__ == "__main__":
    main()
