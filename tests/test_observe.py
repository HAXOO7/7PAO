#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""观察层单元测试（textlog 脱敏 / records / observe 只读接口，离线 mock）。"""

import json

from src.submit import textlog, records, observe
from src.submit.client import ProtocolError
from src.submit.records import RecordRow


class _Quiet:
    def __call__(self, *_a, **_k):
        return None


def _quiet():
    return _Quiet()


# ---------------------------------------------------------------- textlog

class TestTextlog:
    def test_mask_long(self):
        assert textlog.mask("abcdef1234567890") == "abcd****7890"

    def test_mask_short_all_masked(self):
        assert textlog.mask("x") == "****"
        assert textlog.mask("") == "****"

    def test_mask_multibyte_safe(self):
        # 不劈多字节
        assert textlog.mask("中文字符测试多字节") == "中文字符****试多字节"

    def test_truncate_by_char(self):
        assert textlog.truncate("abcdef", 3) == "abc"
        assert textlog.truncate("abcdef", 0) == ""

    def test_classify_prefixes(self):
        assert textlog.classify("√ 完成")[0] is textlog.LogKind.OK
        assert textlog.classify("× 驳回")[0] is textlog.LogKind.ERR
        assert textlog.classify("⚠ 注意")[0] is textlog.LogKind.WARN
        assert textlog.classify("普通")[0] is textlog.LogKind.PLAIN

    def test_redact_json_sensitive_case_insensitive(self):
        out = textlog.redact_json({"Token": "abcdef1234567890",
                                   "data": {"PASSWORD": "x", "n": 3}})
        assert out["Token"] == "abcd****7890"
        assert out["data"]["PASSWORD"] == "****"
        assert out["data"]["n"] == 3

    def test_redact_json_nested_list(self):
        out = textlog.redact_json([{"secret": "abcdef1234567890"}])
        assert out[0]["secret"] == "abcd****7890"


# ------------------------------------------------------- records (mock)

class FakeRecordsClient:
    def __init__(self, rows=None, detail=None, error=False):
        self.rows = rows or []
        self.detail = detail or {}
        self.error = error

    def request(self, method, url, body=None):
        if self.error:
            raise ProtocolError("接口不可用")
        if "get_one_record" in url:
            biz = {"error": 10000, "data": json.dumps(self.detail)}
            return json.dumps(biz)
        biz = {"error": 10000, "data": json.dumps({"list": self.rows})}
        return json.dumps(biz)


def _row(rrid, dis=3000, t=1800, freq=150, complete=True):
    return {"rrid": rrid, "totalDis": dis, "totalTime": t, "avgStepFreq": freq,
            "complete": complete, "calorie": 300, "avgPower": 200,
            "totalSteps": 3600, "uuid": "u", "statusInfo": "有效", "startTime": 1}


class TestRecords:
    def test_fetch_records_sorted_desc(self):
        c = FakeRecordsClient(rows=[_row(10), _row(30), _row(20)])
        rows = records.fetch_records(c, log=_quiet())
        assert [r.rrid for r in rows] == [30, 20, 10]
        assert isinstance(rows[0], RecordRow)

    def test_fetch_records_unavailable_empty(self):
        c = FakeRecordsClient(error=True)
        assert records.fetch_records(c, log=_quiet()) == []

    def test_fetch_detail_parses_reasonlist(self):
        detail = {"rrid": 5, "totalDis": 3000, "totalTime": 1800,
                  "reasonList": [{"reason": "配速", "complete": True},
                                  {"reason": "步频", "complete": False}]}
        c = FakeRecordsClient(detail=detail)
        d = records.fetch_detail(c, 5, log=_quiet())
        assert d["reasonList"][0]["complete"] is True
        assert d["reasonList"][1]["complete"] is False

    def test_fetch_detail_unavailable_empty(self):
        c = FakeRecordsClient(error=True)
        assert records.fetch_detail(c, 5, log=_quiet()) == {}


# ------------------------------------------------------- observe (mock)

class FakeObserveClient:
    def __init__(self, semester=None, rank=None, error=False, unid="2002"):
        self.semester = semester or {}
        self.rank = rank or []
        self.error = error

    class _Creds:
        unid = "2002"

    @property
    def creds(self):
        self._c = FakeObserveClient._Creds()
        return self._c

    def request(self, method, url, body=None):
        if self.error:
            raise ProtocolError("接口不可用")
        if "rank" in url or "historyRank" in url or "indoor" in url:
            biz = {"error": 10000, "data": json.dumps({"list": self.rank})}
            return json.dumps(biz)
        # semester summary / personal
        biz = {"error": 10000, "data": json.dumps(self.semester)}
        return json.dumps(biz)


class TestObserve:
    def test_fetch_semester_summary(self):
        c = FakeObserveClient(semester={"sname": "2026 春", "semesterDis": 20000,
                                        "semesterValidDis": 12000,
                                        "semesterCount": 50, "semesterValidCount": 30})
        s = observe.fetch_semester(c, log=_quiet())
        assert s["sname"] == "2026 春"
        assert s["semesterValidCount"] == 30

    def test_fetch_semester_unavailable_none(self):
        c = FakeObserveClient(error=True)
        assert observe.fetch_semester(c, log=_quiet()) is None

    def test_fetch_rank_main(self):
        c = FakeObserveClient(rank=[{"sort": 1, "name": "张三", "length": 5000}])
        rows = observe.fetch_rank(c, kind="main", log=_quiet())
        assert rows and rows[0]["name"] == "张三"

    def test_fetch_rank_unavailable_empty(self):
        c = FakeObserveClient(error=True)
        assert observe.fetch_rank(c, kind="main", log=_quiet()) == []
