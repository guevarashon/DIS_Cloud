import webview

html = """
<html>
<head>
<style>
body { font-family: Arial; margin: 40px; color: #222; }
h1 { text-align: center; }
.box { border: 1px solid #888; padding: 20px; margin-top: 25px; }
</style>
</head>
<body>
<h1>DIS - Print Preview Test</h1>
<p>This is a test of the embedded Microsoft Edge preview.</p>
<div class="box">
<h2>Sample Customer Release Slip</h2>
<p>Customer: Test Customer</p>
<p>Item: Sample Part</p>
<p>Quantity: 2</p>
<p><b>GRAND TOTAL: PHP 1,000.00</b></p>
</div>
</body>
</html>
"""

webview.create_window(
    "DIS - In-App Print Preview Test",
    html=html,
    width=900,
    height=650
)

webview.start(gui="edgechromium")
