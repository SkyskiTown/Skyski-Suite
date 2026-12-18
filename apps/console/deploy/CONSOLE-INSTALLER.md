# Console Docker 一键部署 (验收中)

正式方案: 单个 Console 应用镜像, 保持标准 Compose 结构, Nginx 在同一 Debian 宿主机提供 HTTPS。该结构与 MCSManager 一键安装器兼容。

需要 Debian x86-64、Docker 和 Docker Compose、Python 3、OpenSSL、已启动 Nginx、真实 DNS 和可信 HTTPS 证书。尚未部署 Console 时使用本脚本; 不用于迁移或覆盖现有数据。脚本不自动修改 DNS、申请证书或安装系统依赖。

在私密仓库下载正式安装包 (尚待验收和上传), 解压到服务器专用目录 (例如 /opt/Skyski-Console)。保留所有文件, 包括 compose.yaml 和 deploy/render_nginx.py。离线包同时包含预构建镜像、来源和校验值, 脚本自动校验并导入; 从可信源代码目录运行则使用 Compose 构建镜像。

在解压目录打开 Debian 终端:

```bash
sudo python3 deploy-console.py
```

依提示填写基础域名 (例如 suite.example), 实际证书和私钥路径, 管理员用户名和密码。按照终端一次性显示的 TOTP 密钥和恢复码设置手机身份验证器, 输入动态验证码完成真实登录检查。

脚本自动创建 .env、数据卷、唯一管理员、Nginx 配置和空服务列表, 启动容器并验证 HTTPS/强制二步验证。部署完成后访问 https://console.你的基础域名。MCSManager 安装器需填写相同项目目录。8090 只映射至服务器回环地址; 不公开内部 API。

备份: 正常停止 Console 后备份 Compose 数据卷、.env、deploy/services.local.json 及 Nginx 配置。请妥善保存身份验证器恢复资料。失败时保留新数据库及对应密钥, 不自动删除旧数据; 脚本不保证每种异常都能完全回退。

当前脚本尚未完成正式 CI 验收, 不建议用于生产。真实安装包应从私密仓库的验收工件取得, 不公开项目源码、账户或实际部署密钥。
