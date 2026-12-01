"""Small native window for a robot page or a standalone output preview."""

def open_window(url, title='Jaeger', width=1440, height=900):
    import webview
    webview.create_window(title, url, width=width, height=height, min_size=(640, 480), background_color='#101720')
    webview.start()
