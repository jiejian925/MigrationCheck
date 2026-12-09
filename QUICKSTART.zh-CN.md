# Migration Check 中文快速上手

1. 解压 Windows 发行包，双击 **MigrationCheck.exe**。移动程序时请保留整个目录。从源码运行则双击 **Launch.bat**，首次运行会使用 64 位 Python 3.13 创建环境并安装依赖。
2. 点击 **Try sample files** 运行离线演示。查看差异并点击 **Download Excel report** 下载报告。
3. 在 **Validation mode** 选择验证方式。**Ref table** 比较列值频次，**Fact table** 按日期或 WHERE 条件检查频次与度量总和，**SQL results** 比较两端查询结果，**Files** 比较 Excel 或 CSV。
4. 点击 **How to use** 查看内置教程。填写 **Source** 和 **Target**、确认比较范围后点击 **Run validation**。文件模式不需要数据库账户。在 **Comparison options** 可以设置行键、列映射、日期时区、列级规则和行数上限。

## Teradata 和 BigQuery

- Teradata 使用单独安装的 64 位官方 ODBC 驱动。选择 **Direct endpoint** 输入数据库或网关的主机名、TLS 端口，并选择数据库账号或 LDAP 登录。如果 IT 提供了单独的 HTTP 代理地址，填写 **HTTP proxy address**。企业单点登录或代理需要身份认证时，使用 IT 配置的 **Existing Windows DSN**。
- BigQuery 可以使用本机的 Google 凭据，也可以选择 **Service account JSON key** 上传已有的服务账号密钥。结算项目留空时使用凭据的默认项目。两个账户均应使用只读的数据权限，并选择相同迁移批次的数据。
- Snowflake 可使用浏览器 SSO、密码加 MFA 或密钥对。Azure Synapse 专用池可使用 SQL 登录、Microsoft Entra 浏览器登录或服务主体。Databricks 使用 OAuth 或令牌，并提供 SQL Warehouse 的主机名和 HTTP Path。Redshift 的 IAM 和企业登录在 DSN 中配置。
- 点击 **Test connection** 测试各端连接。配置文件和报告不保存账号、密码、密钥文件或 Teradata 代理地址。点击 **Clear credentials** 清空表单里的凭据。
- 普通验证默认忽略文本大小写和首尾空格，时间比较到秒。需要检查这些差异时，可启用严格比较。如果 CSV 与 Excel 的数字列类型不同，可在列规则中明确设为 decimal 或 integer。

[完整说明与平台状态](README.md) · [可选规则辅助](skills/canonicalization-rules/SKILL.md)

## 无需数据库账户的验证

点击 **Run offline checks** 即可在本机用合成数据检查六个平台之间的 30 个迁移方向，每个方向九个场景。Excel 报告包含生成的 SQL、预期结果和实际结果。实际迁移也可用 **Files** 比较同一批次的两端导出文件。真实连接、驱动和权限需单独验收。
