豆包写作 Windows 本地版
======================

1. 双击 DoubaoWriting.exe 启动，默认打开独立桌面窗口（基于 Microsoft Edge WebView2）；如果系统缺少 WebView2，会自动回退到默认浏览器打开。
2. 数据库和运行数据保存在本目录的 data 文件夹中，升级时请保留该文件夹。
3. 如需配置模型，将 .env.example 复制为本目录下的 .env，再填写 OPENAI_API_KEY、OPENAI_BASE_URL、DEFAULT_MODEL。
4. 关闭桌面窗口即可停止本地服务；如果回退到浏览器，关闭后台进程（任务管理器中的 DoubaoWriting.exe）即可停止。
5. 如果 8765 端口被占用，程序会自动尝试后续端口。
6. 运行日志保存在 data\logs\desktop.log。