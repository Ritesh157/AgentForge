# Security assessment

Kept by Euron Code since day zero (2026-11-28 07:14). Every scan is logged at the end; this file is rewritten from `findings.json` after each one, so edit the code, not this file.

These are automatic, pattern-based checks run on this computer. They point at places to look at, not proof of a vulnerability: review each one. To accept a line as safe, add `euron: ignore-security` in a comment on it.

## Open findings in your code (0)

None. Keep it that way: Euron Code rescans every file it changes.

## In tests and fixtures (shown at lower severity: usually dummy values) (21)

| Severity | Where | Issue | What to do | Since |
|---|---|---|---|---|
| low | `tests/test_api_endpoints.py:164` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_api_endpoints.py:172` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_api_endpoints.py:189` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_api_endpoints.py:194` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_api_endpoints.py:274` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_api_endpoints.py:43` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_api_endpoints.py:62` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_audit_log.py:189` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-12 |
| low | `tests/test_auth_endpoints.py:180` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-02 |
| low | `tests/test_auth_endpoints.py:227` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-02 |
| low | `tests/test_auth_endpoints.py:27` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-02 |
| low | `tests/test_auth_endpoints.py:80` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-02 |
| low | `tests/test_cloud_deploy.py:188` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-14 |
| low | `tests/test_dpdp_compliance.py:57` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-12 |
| low | `tests/test_integration_flow.py:144` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_integration_flow.py:149` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_integration_flow.py:377` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_integration_flow.py:382` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-13 |
| low | `tests/test_openai_client.py:109` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-02 |
| low | `tests/test_openai_client.py:218` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-02 |
| low | `tests/test_openai_client.py:294` | Hard-coded password or secret (SEC004) | Move the value to an environment variable or secret manager; never commit real credentials. | 2026-12-02 |

## Resolved (0)

Nothing resolved yet.

## Scan log

- 2026-12-14 03:05 · after task: In Phase 10, We have created many code components. Create th · 1 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 03:03 · after task: In Phase 10, We have created many code components. Create a  · 1 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 02:59 · after task: In Phase 10, We have created many code components. Create @i · 1 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 02:52 · after task: In Phase 10, We have created many code components. I want to · 1 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 02:44 · after task: At the end give me the short description what I have to writ · 1 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 02:28 · after task: can you run the application locally? · 1 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 02:24 · after task: update @README.md such as Add a new section (e.g. "Testing", · 1 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 02:17 · after task: continue · 9 files · 0 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 02:06 · after task: You have access to all the files in my project root director · 15 files · 1 new, 0 resolved · 0 open; plus 21 in tests
- 2026-12-14 01:41 · after task: You have access to all the files in my project root director · 12 files · 0 new, 0 resolved · 0 open; plus 20 in tests
- 2026-12-14 01:12 · after task: @TASKS.md change the status of P10-3 to Done ✅ only if it is · 1 files · 0 new, 0 resolved · 0 open; plus 20 in tests
- 2026-12-14 00:53 · after task: You have access to all the files in my project root director · 2 files · 0 new, 0 resolved · 0 open; plus 20 in tests
- 2026-12-14 00:33 · after task: You have access to all the files in my project root director · 12 files · 0 new, 0 resolved · 0 open; plus 20 in tests
- 2026-12-14 00:17 · after task: @TASKS.md change the status of P10-1 to Done ✅ if it is done · 1 files · 0 new, 0 resolved · 0 open; plus 20 in tests
- 2026-12-14 00:16 · after task: You have access to all the files in my project root director · 9 files · 0 new, 0 resolved · 0 open; plus 20 in tests
- 2026-12-13 23:27 · rules updated: rechecked 6 files · 6 files · 0 new, 0 resolved · 0 open; plus 20 in tests
- 2026-12-13 06:53 · after task: In Phase 9, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 06:51 · after task: In Phase 9, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 06:48 · after task: In Phase 9, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 06:46 · after task: In Phase 9, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 06:44 · 8 files changed outside Euron Code · 8 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 06:38 · after task: You have access to all the files in my project root director · 2 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 06:17 · after task: You have access to all the files in my project root director · 3 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 05:50 · after task: continue · 2 files · 0 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 05:42 · after task: You have access to all the files in my project root director · 2 files · 7 new, 0 resolved · 20 open (20 medium)
- 2026-12-13 01:47 · after task: You have access to all the files in my project root director · 4 files · 4 new, 0 resolved · 13 open (13 medium)
- 2026-12-13 01:29 · after task: @TASKS.md kindly change the status of P9-1 to Done ✅ <attach · 1 files · 0 new, 0 resolved · 9 open (9 medium)
- 2026-12-13 01:23 · after task: You have access to all the files in my project root director · 1 files · 0 new, 0 resolved · 9 open (9 medium)
- 2026-12-13 01:16 · 25 files changed outside Euron Code · 25 files · 0 new, 0 resolved · 9 open (9 medium)
- 2026-12-12 03:28 · after task: In Phase 8, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 9 open (9 medium)
- 2026-12-12 03:23 · after task: In Phase 8, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 9 open (9 medium)
- 2026-12-12 03:17 · after task: In Phase 8, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 9 open (9 medium)
- 2026-12-12 03:12 · after task: In Phase 8, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 9 open (9 medium)
- 2026-12-12 02:56 · after task: You have access to all the files in my project root director · 17 files · 1 new, 0 resolved · 9 open (9 medium)
- 2026-12-12 02:18 · after task: You have access to all the files in my project root director · 3 files · 0 new, 0 resolved · 8 open (8 medium)
- 2026-12-12 02:03 · after task: You have access to all the files in my project root director · 6 files · 0 new, 0 resolved · 8 open (8 medium)
- 2026-12-12 01:30 · after task: mark P8-1 to Done ✅ · 1 files · 0 new, 0 resolved · 8 open (8 medium)
- 2026-12-12 01:13 · after task: You have access to all the files in my project root director · 6 files · 1 new, 0 resolved · 8 open (8 medium)
- 2026-12-12 01:03 · rules updated: rechecked 2 files · 2 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 08:42 · 16 files changed outside Euron Code · 16 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 08:27 · after task: In Phase 7, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 08:21 · after task: In Phase 7, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 08:16 · after task: In Phase 7, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 08:10 · after task: In Phase 7, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 08:02 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 07:37 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 04:24 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 04:08 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 03:43 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 03:06 · after task: You have access to all the files in my project root director · 6 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-08 00:00 · 17 files changed outside Euron Code · 17 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 01:47 · after task: In Phase 6, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 01:44 · after task: In Phase 6, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 01:38 · after task: In Phase 6, We have created many code components. Create @in · 2 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 01:36 · after task: In Phase 6, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 01:00 · after task: y · 4 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 00:51 · after task: You have access to all the files in my project root director · 9 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 00:33 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-07 00:10 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 23:45 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 23:33 · after task: You have access to all the files in my project root director · 6 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 23:26 · 14 files changed outside Euron Code · 14 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 00:34 · after task: In Phase 5, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 00:31 · after task: In Phase 5, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 00:27 · after task: In Phase 5, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 00:22 · after task: In Phase 5, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 00:13 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-06 00:02 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-05 23:47 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-05 23:17 · after task: You have access to all the files in my project root director · 6 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-05 23:06 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-05 06:47 · 16 files changed outside Euron Code · 16 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 04:40 · after task: In Phase 4, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 04:32 · after task: create this file at @internal/Infra_design_evolution/ folder · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 04:26 · after task: In Phase 4, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 04:08 · after task: In Phase 4, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 04:01 · after task: In Phase 4, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 03:50 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 01:58 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 01:25 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 00:49 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 00:32 · after task: continue · 5 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-04 00:24 · after task: You have access to all the files in my project root director · 8 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-03 21:40 · 9 files changed outside Euron Code · 9 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-03 00:10 · after task: create the file @internal/QnA/ <attached-file path="internal · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-03 00:07 · after task: In Phase 3, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-03 00:01 · after task: In Phase 3, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-02 23:57 · after task: In Phase 3, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-02 23:52 · after task: In Phase 3, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 7 open (7 medium)
- 2026-12-02 23:34 · after task: You have access to all the files in my project root director · 6 files · 3 new, 0 resolved · 7 open (7 medium)
- 2026-12-02 22:42 · after task: You have access to all the files in my project root director · 7 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 22:16 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 21:51 · 5 files changed outside Euron Code · 5 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 10:14 · after task: read @TASKS.md file and mark the status of P3-1 to Done ✅ <a · 1 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 09:59 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 09:40 · 14 files changed outside Euron Code · 14 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 04:10 · after task: In Phase 2, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 04:06 · after task: In Phase 2, We have created many code components. Create a f · 1 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 04:02 · after task: In Phase 2, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 03:59 · after task: In Phase 2, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 03:52 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 02:34 · after task: You have access to all the files in my project root director · 3 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 02:19 · after task: read @TASKS.md and Marked P2-2 done ✅ <attached-file path="T · 1 files · 0 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 02:12 · after task: You have access to all the files in my project root director · 10 files · 4 new, 0 resolved · 4 open (4 medium)
- 2026-12-02 01:46 · after task: You have access to all the files in my project root director · 5 files · 0 new, 0 resolved · 0 open
- 2026-12-01 01:23 · after task: In Phase 1, We have created many code components. Create the · 1 files · 0 new, 0 resolved · 0 open
- 2026-12-01 01:19 · after task: there is no Phase1_Infra_design_evolution.md file in @intern · 1 files · 0 new, 0 resolved · 0 open
- 2026-12-01 01:12 · after task: In Phase 1, We have created many code components. Create @in · 1 files · 0 new, 0 resolved · 0 open
- 2026-12-01 01:09 · after task: In Phase 1, We have created many code components. I want to  · 1 files · 0 new, 0 resolved · 0 open
- 2026-12-01 01:04 · after task: Write (or improve) EURON.md at the project root: the memory  · 1 files · 0 new, 0 resolved · 0 open
- 2026-12-01 01:02 · 23 files changed outside Euron Code · 23 files · 0 new, 0 resolved · 0 open
- 2026-12-01 00:51 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 0 open
- 2026-12-01 00:04 · after task: You have access to all the files in my project root director · 4 files · 0 new, 0 resolved · 0 open
- 2026-11-30 23:31 · after task: You have access to all the files in my project root director · 9 files · 0 new, 0 resolved · 0 open
- 2026-11-30 23:03 · after task: You have access to all the files in my project root director · 9 files · 0 new, 0 resolved · 0 open
- 2026-11-30 22:11 · after task: You have access to all the files in my project root director · 8 files · 0 new, 0 resolved · 0 open
- 2026-11-28 08:07 · after task: You have access to all the files in my project root director · 1 files · 0 new, 0 resolved · 0 open
- 2026-11-28 07:55 · after task: with the help of plan above, create PLAN.md file · 1 files · 0 new, 0 resolved · 0 open
- 2026-11-28 07:14 · day zero: full scan · 0 files · 0 new, 0 resolved · 0 open
