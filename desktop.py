"""Desktop window launcher: FastAPI in background + PyWebView window.
Falls back to browser if PyWebView is unavailable."""
import threading, time, webbrowser
import app as appmod

def main():
    port = appmod.pick_port(8000)
    url = f"http://127.0.0.1:{port}"
    def serve():
        import uvicorn
        uvicorn.run(appmod.app, host="127.0.0.1", port=port, log_level="warning")
    threading.Thread(target=serve, daemon=True).start()
    import urllib.request
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/api/health", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    try:
        import webview
        webview.create_window("Laptop Longevity", url, width=1280, height=860)
        webview.start()
    except Exception:
        webbrowser.open(url)
        threading.Event().wait()

if __name__ == "__main__":
    main()
