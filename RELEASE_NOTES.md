# DualNet Splitter v1.1.0

DualNet Splitter adds optional Cloudflare WARP routing and more control over how Windows applications use Wi-Fi and Ethernet.

## What's new

- Enable **WARP** in the dashboard or tray to route gaming and default Wi-Fi traffic through a connected Cloudflare WARP adapter. DualNet uses physical Wi-Fi when WARP is offline and keeps matching download traffic on Ethernet while Ethernet is available.
- Use the integrated **Rule Editor** to pick running processes, add domain rules, and choose a default route. The supplied rules route Chrome Remote Desktop through physical Wi-Fi and Parsec through Ethernet when available.
- Open **Live Connections** with **F2** to see active TUN connections and their routes. The dashboard and compact monitor show CPU, RAM, and GPU memory usage where Windows exposes those counters.
- Pin the compact window to a screen corner, choose a display, and use the right-click menu to access routing, display, and adapter controls.
- The optional HTTP and SOCKS5 proxies require Ethernet for outbound connections.

## Download and run

1. Download **DualNet-Splitter-v1.1.0-windows-x64.zip** for Windows 10 or 11 x64 and compare its SHA-256 hash with **SHA256SUMS.txt**.
2. Extract the complete archive to a writable folder and run **DualNet.exe**. Approve the Windows elevation prompt. The executable is unsigned.
3. Connect Wi-Fi and Ethernet and turn on **TUN Mode**. The first activation downloads and verifies sing-box and Wintun.
4. To use the WARP option, connect Cloudflare WARP separately and enable **WARP** in DualNet.

If you're upgrading from v1.0.0 and have customized `routing_rules.json`, keep a copy and merge your rules into the new file.

[Full changelog](https://github.com/AhmadNadaStudent/DualNet-Splitter/compare/v1.0.0...v1.1.0)
