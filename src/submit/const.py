#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""NetSecKit 4.2.4 协议常量（移植自 pace-forge src/crypto/consts.rs）。

数值均为「能对上服务器」的实机经验值，跨版本（7.3.11 → 7.4.21）未变。
"""

# 请求签名盐。公开常量，安全性不依赖它保密（见 sign.py 说明）。
SIGN_SALT = "2slhe02lsfiwowlcixisla_sls-_slaor"

# 请求 RSA 公钥（PKCS#1，1024-bit DER，base64）：加密每次请求随机生成的 AES-128 key。
REQ_RSA_PKCS1_B64 = (
    "MIGJAoGBALmmqVPOwY1mTVHGEfg7jHck1MNXsVtUfrqY99bm/W2cjLi3LvG/wMYw"
    "bhmf9O+y3CUlZ5g4AMd2Ly4XbWUloG/O8+1USGJ8ddmrzbl8j2EZi0OhpVCYI381"
    "+zZ0qa3z1cOuG2XdJnE7pO6Y4JNC37miqMXYmjejVi2QDIbONomfAgMBAAE="
)

# 响应验签公钥（SPKI，1024-bit DER，base64）：验服务端对响应明文的 PKCS#1 v1.5 签名。
RESP_VERIFY_SPKI_B64 = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDMs6bFhb5lrf/xqwtNcKVHW09c"
    "oMbtLAmr9Rti7vnSnVroFuLHJEzxMqPQeItByr1Fu4RAQMR/aq/oknn53kCOuSaV"
    "sd9mnDCusrs7GmExDxlKe2pNAKTEZnT1FITQYT2SJkeCZ8iBKujqN61C3SXQ4Xa8"
    "QRr2uMTicec6XC08WQIDAQAB"
)

# 每次请求 AES key 的字符集。
KEY_ALPHABET = b"abcdefghijklmnopqrstuvwxyz0123456789"
# keyData 四段拼接用的固定尾巴。
KEYDATA_TAIL = "ABCDEFGHIJKLMN12"
# 请求信封的协议版本标识。
PROTO_VERSION = "101"
# 业务成功码 / 服务端内部故障码。
CODE_OK = 10000
CODE_SERVER_FAULT = -10000

# 网关主机。
HOSTS = {
    "run": "https://run.gxapp.iydsj.com",
    "discovery": "https://discovery.gxapp.iydsj.com",
    "datapoint": "https://datapoint.gxapp.iydsj.com",
    "partner": "https://partner.iydsj.com",
}

# 登录链路（对齐 Neko HAXOO7/runOO7 api/login.rs 现行版本号；旧 v78 已 404）。
LOGIN_GEECHECK_PATH = "/api/v65/security/checkGeeUse"
LOGIN_GEEVALIDATE_PATH = "/api/v70270/security/geevalidate"
LOGIN_PATH = "/api/v70100/login"
LOGIN_LOGOUT_PATH = "/api/v6/user/logout"
# bizType=0 静态 captcha_id（Neko CAPTCHA_ID_BIZ0，GT4 会话直接使用）。
CAPTCHA_ID_BIZ0 = "8c065103d81f5fd3efec8ad3e3a84c30"
