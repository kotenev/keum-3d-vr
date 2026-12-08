"""Loopback job API checks with deterministic, inexpensive compute substitutes."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import threading
import unittest
from unittest.mock import patch

import numpy as np

from .server import Jobs, LaboratoryHandler, make_server, strict_json


PARAMETERS={"duration_s":0.,"uv_step_nm":20.,"visible_step_nm":25.,"n_streams":2}


def small_result(config,progress=None):
    if progress:progress({"fraction":np.float64(1),"message":"Готово"})
    return {"status":"completed","parameters":config.to_dict(),"spectrum":np.array([1.,2.]),
            "diagnostics":{"source_unchanged_during_run":True}}


class StrictJSONTests(unittest.TestCase):
    def test_rejects_duplicate_fields_constants_and_float_overflow(self):
        for raw in ('{"parameters":{},"parameters":{}}','{"x":{"a":1,"a":2}}',
                    '{"x":NaN}','{"x":Infinity}','{"x":-Infinity}','{"x":1e999}',
                    '{"x":-1e999}'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):strict_json(raw)
        self.assertEqual(strict_json('{"parameters":{"duration_s":1e-3}}'),{"parameters":{"duration_s":.001}})


class JobManagerTests(unittest.TestCase):
    def test_only_one_concurrent_calculation_is_accepted(self):
        started=threading.Event();release=threading.Event()
        def held(config,progress=None):
            started.set()
            if not release.wait(5):raise RuntimeError("Test runner was not released")
            return small_result(config,progress)
        jobs=Jobs(runner=held)
        try:
            accepted=jobs.submit(PARAMETERS)
            self.assertTrue(started.wait(2))
            def submit():
                try:return jobs.submit(PARAMETERS)
                except BlockingIOError:return "busy"
            with ThreadPoolExecutor(max_workers=8) as pool:
                answers=list(pool.map(lambda _:submit(),range(16)))
            self.assertEqual(answers,["busy"]*16)
            self.assertEqual(len(jobs.records),1)
            self.assertEqual(jobs.get(accepted)["status"],"running")
        finally:
            release.set();jobs.close()
        self.assertEqual(jobs.get(accepted)["status"],"completed")

    def test_completed_job_retention_is_bounded_and_newest_is_kept(self):
        jobs=Jobs(runner=small_result,capacity=2)
        ids=[]
        try:
            for _ in range(3):
                ids.append(jobs.submit(PARAMETERS))
                # The single worker executes this fence after its current job.
                jobs.executor.submit(lambda:None).result(timeout=2)
            self.assertIsNone(jobs.get(ids[0]))
            self.assertEqual(set(jobs.records),set(ids[1:]))
            self.assertTrue(all(jobs.get(i)["status"]=="completed" for i in ids[1:]))
        finally:jobs.close()

    def test_worker_failure_and_changed_sources_are_failed_jobs(self):
        def thrown(config,progress=None):raise ArithmeticError("Numerical test failure")
        def changed(config,progress=None):return {"diagnostics":{"source_unchanged_during_run":False}}
        for runner,expected in [(thrown,"ArithmeticError"),(changed,"RuntimeError")]:
            with self.subTest(expected=expected):
                jobs=Jobs(runner=runner)
                try:
                    key=jobs.submit(PARAMETERS)
                    jobs.executor.submit(lambda:None).result(timeout=2)
                    record=jobs.get(key)
                    self.assertEqual(record["status"],"failed")
                    self.assertEqual(record["error"]["type"],expected)
                    self.assertNotIn("result",record)
                finally:jobs.close()

    def test_resource_limit_rejects_work_before_dispatch(self):
        called=threading.Event()
        def runner(config,progress=None):called.set();return small_result(config,progress)
        jobs=Jobs(runner=runner)
        try:
            with self.assertRaisesRegex(ValueError,"resource limit"):
                jobs.submit({"duration_s":3600,"coupling_step_s":60,"uv_step_nm":.5,
                             "visible_step_nm":1,"vertical_refinement":3,"n_streams":32})
            self.assertFalse(called.is_set())
            self.assertEqual(jobs.records,{})
        finally:jobs.close()

    def test_resource_limit_counts_both_main_step_radiation_solves(self):
        # This used to pass the work limit because only one of the two
        # radiation solves in each main coupling interval was counted.
        called=threading.Event()
        def runner(config,progress=None):called.set();return small_result(config,progress)
        jobs=Jobs(runner=runner)
        try:
            with self.assertRaisesRegex(ValueError,"resource limit"):
                jobs.submit({"duration_s":600,"coupling_step_s":60,
                             "uv_step_nm":10,"visible_step_nm":20,
                             "vertical_refinement":8,"n_streams":4})
            self.assertFalse(called.is_set())
            self.assertEqual(jobs.records,{})
        finally:jobs.close()


class HTTPJobAPITests(unittest.TestCase):
    def setUp(self):
        self.jobs=Jobs(runner=small_result,capacity=2)
        self.log_patch=patch.object(LaboratoryHandler,"log_message",lambda *args,**kwargs:None)
        self.log_patch.start()
        self.server=make_server(0,jobs=self.jobs)
        self.thread=threading.Thread(target=lambda:self.server.serve_forever(poll_interval=.01),daemon=True)
        self.thread.start()
        self.port=self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown();self.thread.join(timeout=2)
        self.server.server_close();self.jobs.close();self.log_patch.stop()

    def request(self,method,path,body=None,headers=None):
        connection=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        try:
            connection.request(method,path,body=body,headers=headers or {})
            response=connection.getresponse();raw=response.read()
            return response.status,dict(response.getheaders()),strict_json(raw)
        finally:connection.close()

    def post(self,body,headers=None):
        return self.request("POST","/api/atmosphere/run",body,{"Content-Type":"application/json",**(headers or {})})

    def test_submit_poll_and_capabilities_are_valid_json(self):
        status,headers,caps=self.request("GET","/api/atmosphere/capabilities")
        self.assertEqual(status,200);self.assertTrue(caps["compute_available"])
        self.assertIn("source_binding",caps)
        status,headers,accepted=self.post(json.dumps({"parameters":PARAMETERS}))
        self.assertEqual(status,202)
        self.assertEqual(headers["Cache-Control"],"no-store")
        self.jobs.executor.submit(lambda:None).result(timeout=2)
        status,headers,record=self.request("GET","/api/atmosphere/jobs/"+accepted["id"])
        self.assertEqual(status,200);self.assertEqual(record["status"],"completed")
        self.assertEqual(record["result"]["spectrum"],[1.,2.])
        self.assertEqual(record["progress"]["fraction"],1.)
        self.assertEqual(headers["X-Content-Type-Options"],"nosniff")

    def test_request_object_types_numbers_and_duplicate_keys_are_rejected(self):
        bodies=['{"parameters":null}','{"parameters":[]}','{"parameters":{},"extra":1}',
                '{"parameters":{"duration_s":NaN}}','{"parameters":{"duration_s":1e999}}',
                '{"parameters":{"duration_s":0,"duration_s":1}}','{"parameters":{"solar_scale":true}}',
                '{"parameters":{"unknown":1}}','{"parameters":{"n_streams":3}}','[]']
        for raw in bodies:
            with self.subTest(raw=raw):
                status,_,result=self.post(raw)
                self.assertEqual(status,400,result)
        self.assertEqual(self.jobs.records,{})

    def test_host_origin_media_type_size_and_unknown_routes(self):
        body=json.dumps({"parameters":PARAMETERS})
        for headers in ({"Host":"example.invalid"},{"Origin":"https://example.invalid"},
                        {"Origin":"http://127.0.0.1:1"}):
            with self.subTest(headers=headers):self.assertEqual(self.post(body,headers)[0],403)
        self.assertEqual(self.request("POST","/api/atmosphere/run",body,{"Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.post(body,{"Content-Length":"65537"})[0],413)
        self.assertEqual(self.post("",{"Content-Length":"0"})[0],413)
        self.assertEqual(self.request("GET","/api/atmosphere/jobs/missing")[0],404)
        self.assertEqual(self.request("GET","/api/atmosphere/missing")[0],404)

    def test_busy_http_response_is_429_until_running_work_finishes(self):
        started=threading.Event();release=threading.Event()
        def held(config,progress=None):
            started.set()
            if not release.wait(4):raise RuntimeError("Test runner release timed out")
            return small_result(config,progress)
        self.jobs.runner=held
        try:
            body=json.dumps({"parameters":PARAMETERS})
            self.assertEqual(self.post(body)[0],202)
            self.assertTrue(started.wait(2))
            status,_,message=self.post(body)
            self.assertEqual(status,429)
            self.assertIn("already running",message["error"])
        finally:release.set()


if __name__=="__main__":
    unittest.main()
