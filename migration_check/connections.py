"""Vendor-approved connection options for the Windows ODBC drivers."""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from .core import ValidationError

CONNECTION_FIELDS = ("connection", "bq_location", "connect_mode", "host", "port", "database",
                     "warehouse", "http_path", "td_proxy")
DIRECT_AUTH = {
    "teradata": ("password", "ldap"),
    "redshift": ("password",),
    "snowflake": ("snow-sso", "snow-mfa", "snow-key"),
    "synapse": ("entra", "password", "entra-service"),
    "databricks": ("dbx-browser", "dbx-service", "dbx-pat"),
}
SECRET_FIELDS = {
    "password": ("user", "password"), "ldap": ("user", "password"),
    "snow-sso": ("user",), "snow-mfa": ("user", "password"),
    "snow-key": ("user", "key_path"), "entra": ("user",),
    "entra-service": ("client_id", "token"), "dbx-service": ("client_id", "token"),
    "dbx-pat": ("token",),
}
DRIVERS = {
    "teradata": (r"Teradata Database ODBC Driver(?: \d+(?:\.\d+)*)?|Teradata", "Teradata ODBC Driver"),
    "redshift": (r"Amazon Redshift ODBC Driver \(x64\)|Amazon Redshift \(x64\)", "Amazon Redshift ODBC Driver 2.x"),
    "snowflake": (r"Snowflake(?:DSIIDriver| ODBC(?: Driver)?)", "Snowflake ODBC Driver"),
    "synapse": (r"ODBC Driver 18 for SQL Server", "Microsoft ODBC Driver 18 for SQL Server"),
    "databricks": (r"Databricks(?: OSS)? ODBC Driver|Simba Spark ODBC Driver", "Databricks ODBC Driver"),
}


def odbc_value(value):
    text = str(value)
    if any(ord(character) < 32 for character in text):
        raise ValidationError("A connection field contains an unsupported control character.")
    return "{" + text.replace("}", "}}") + "}"


def auth_fields(form, side, platform, method, direct):
    allowed = DIRECT_AUTH.get(platform, ()) if direct else (
        ("", "dsn") if platform == "databricks" else ("", "dsn", "password")
    )
    if method not in allowed:
        raise ValidationError("Select a sign-in method available for this platform and connection type.")
    values = {}
    labels = {"user": "user ID", "password": "database password", "key_path": "private key path",
              "client_id": "application client ID", "token": "personal access token" if method == "dbx-pat" else "client secret"}
    for name in SECRET_FIELDS.get(method, ()):
        value = form.get(side + "_" + name, "")
        if not value.strip():
            raise ValidationError(f"Enter the {labels[name]} for the selected sign-in method.")
        values[name] = value.strip() if name in ("user", "client_id", "key_path") else value
    if method == "snow-key":
        values["key_passphrase"] = form.get(side + "_key_passphrase", "")
    if method == "dbx-browser":
        values["cache_passphrase"] = form.get(side + "_cache_passphrase", "")
    return {"method": method, **values} if direct or method == "dsn" else values


def endpoint(value, label):
    """Accept a host name, or a pasted HTTPS address containing only the host."""
    value = value.strip()
    try:
        if any(ord(character) <= 32 for character in value):
            raise ValueError()
        parsed = urlsplit(value if "://" in value else "//" + value)
        if (not parsed.hostname or parsed.scheme not in ("", "https") or parsed.port is not None
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment
                or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", parsed.hostname)):
            raise ValueError()
        return parsed.hostname
    except ValueError as exc:
        raise ValidationError(f"Enter the {label} as a host name without a port, path, or credentials.") from exc


def port_number(value, default):
    if not value.strip():
        return default
    if not re.fullmatch(r"[0-9]{1,5}", value.strip()) or not 1 <= int(value) <= 65535:
        raise ValidationError("Enter a port number from 1 to 65535.")
    return int(value)


def teradata_proxy(value):
    try:
        if any(ord(character) <= 32 for character in value):
            raise ValueError()
        parsed = urlsplit(value if "://" in value else "http://" + value)
        if (parsed.scheme != "http" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.path not in ("", "/") or parsed.query or parsed.fragment
                or parsed.port == 0):
            raise ValueError()
        host = endpoint(parsed.hostname, "proxy server")
        return "http://" + host + (f":{parsed.port}" if parsed.port else "")
    except (ValueError, ValidationError) as exc:
        raise ValidationError("Enter an HTTP proxy address such as http://proxy.example.com:8080. Use a DSN for proxy authentication.") from exc


def installed_driver(platform, drivers):
    pattern, label = DRIVERS[platform]
    matches = [name for name in drivers if re.fullmatch(pattern, name, re.IGNORECASE)]
    if not matches:
        raise ValidationError(f"Install the 64-bit {label} or use a configured Windows DSN.")
    # Prefer the highest registered version when Teradata installed several.
    return max(matches, key=lambda name: ("oss" in name.casefold(),
                                          tuple(int(x) for x in re.findall(r"\d+", name))))


def direct_options(config, side, platform, auth):
    def get(name):
        return config.get(side + "_" + name, "").strip()

    host = endpoint(get("host"), "database or workspace host")
    method = auth.get("method")
    if method not in DIRECT_AUTH[platform]:
        raise ValidationError("Select a sign-in method for the direct connection.")
    options = {}
    if platform == "teradata":
        options.update(DBCName=host, HTTPS_PORT=port_number(get("port"), 443), SSLMode="Verify-Full",
                       Authentication="LDAP" if method == "ldap" else "TD2")
        if get("td_proxy"):
            options["HTTPS_PROXY"] = teradata_proxy(get("td_proxy"))
    elif platform in ("redshift", "synapse"):
        database = get("database")
        if not database:
            raise ValidationError("Enter the database name." if platform == "redshift" else "Enter the dedicated SQL pool name.")
        if platform == "redshift":
            options.update(Server=host, Port=port_number(get("port"), 5439), Database=database,
                           SSLMode="verify-full", ReadOnly=1)
        else:
            if host.split(".")[0].endswith("-ondemand"):
                raise ValidationError("Enter the dedicated SQL endpoint. Serverless SQL pools are outside this release.")
            options.update(Server=f"tcp:{host},{port_number(get('port'), 1433)}", Database=database,
                           Encrypt="yes", TrustServerCertificate="no",
                           Authentication={"password": "SqlPassword", "entra": "ActiveDirectoryInteractive",
                                           "entra-service": "ActiveDirectoryServicePrincipal"}[method])
    elif platform == "snowflake":
        options.update(Server=host, Authenticator={"snow-sso": "externalbrowser", "snow-mfa": "username_password_mfa",
                                                   "snow-key": "SNOWFLAKE_JWT"}[method])
        for option, field in (("Warehouse", "warehouse"), ("Database", "database")):
            if get(field):
                options[option] = get(field)
        if method == "snow-key":
            key_path = Path(auth.get("key_path", ""))
            # The key remains in the user's existing local file. The vendor driver opens it.
            if not key_path.is_absolute() or str(key_path).startswith("\\\\") or key_path.suffix.lower() not in (".p8", ".pem"):
                raise ValidationError("Enter the full local path to the Snowflake PKCS#8 .p8 or .pem key file.")
            if not key_path.is_file():
                raise ValidationError("The local Snowflake key file could not be found.")
            options["PRIV_KEY_FILE"] = str(key_path)
            if auth.get("key_passphrase"):
                options["PRIV_KEY_FILE_PWD"] = auth["key_passphrase"]
    else:
        http_path = get("http_path")
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", http_path) or ".." in http_path.split("/"):
            raise ValidationError("Enter the HTTP Path from your Databricks SQL warehouse connection details.")
        options.update(Host=host, Port=443, HTTPPath=http_path, SSL=1, ThriftTransport=2)
        if method == "dbx-pat":
            options.update(AuthMech=3, UID="token", PWD=auth["token"])
        elif method == "dbx-browser":
            options.update(AuthMech=11, Auth_Flow=2)
        else:
            options.update(AuthMech=11, Auth_Flow=1, Auth_Client_ID=auth["client_id"],
                           Auth_Client_Secret=auth["token"])
    if auth.get("user") is not None:
        options["UID"] = auth["user"]
    if auth.get("password") is not None:
        options["PWD"] = auth["password"]
    if method == "entra-service":
        options.update(UID=auth["client_id"], PWD=auth["token"])
    return options


def odbc_connection(config, side, platform, auth, drivers):
    mode = config.get(side + "_connect_mode") or "dsn"
    if mode == "direct":
        options = direct_options(config, side, platform, auth)
        driver = installed_driver(platform, drivers())
        if platform == "databricks" and auth["method"] == "dbx-browser":
            if "oss" in driver.casefold():
                options["EnableTokenCache"] = 0
            elif auth.get("cache_passphrase"):
                options["PWD"] = auth["cache_passphrase"]
            else:
                raise ValidationError("This Databricks ODBC driver requires a token-cache passphrase for browser OAuth.")
        return ";".join(f"{key}={odbc_value(value)}" for key, value in {"DRIVER": driver, **options}.items())
    if mode != "dsn":
        raise ValidationError("Select a direct connection or an existing Windows DSN.")
    dsn = config.get(side + "_connection", "").strip()
    if not re.fullmatch(r"[\w .-]+", dsn):
        raise ValidationError("Enter the name of an installed 64-bit Windows ODBC data source (DSN).")
    if auth.get("user") is not None:
        credentials = (("UID", auth["user"]), ("PWD", auth["password"]))
    elif auth.get("method") == "dsn" or platform == "databricks":
        credentials = ()
    else:
        credentials = ((keyword, os.environ.get(side.upper() + "_ODBC_" + field))
                       for keyword, field in (("UID", "USER"), ("PWD", "PASSWORD")))
    return f"DSN={dsn}" + "".join(f";{key}={odbc_value(value)}"
                                  for key, value in credentials if value is not None)
