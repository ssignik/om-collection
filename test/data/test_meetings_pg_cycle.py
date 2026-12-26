#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Copyright 2025 The community Authors.
# A-Tune is licensed under the Mulan PSL v2.
# You may obtain a copy of Mulan PSL v2 at:
#     http://license.coscl.org.cn/MulanPSL2
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY OR FIT FOR A PARTICULAR
# PURPOSE.
# See the License for the specific language governing permissions and
# limitations under the License.
# Create: 2025-12
#
"""周期性会议按期次（cycle_sub / sub_id）展开与参会取数的单元测试.

不连数据库、不打真实接口：PgClient 不参与，MeetingApi / MeetingService 用桩替换。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from data.meetings_pg import get_meeting_model, get_participant_model, Meetings  # noqa: E402

MeetingInfo = get_meeting_model('ut_fact_meeting_info')
Participants = get_participant_model('ut_fact_meeting_participants')

DATE = '2026-12-14'

CYCLE_PARENT = {
    "id": 696, "sponsor": "zhongjun2", "group_name": "infrastructure", "community": "openUBMC",
    "topic": "SIG Infra 会议", "platform": "WeLink", "date": None, "start": None, "end": None,
    "agenda": "", "etherpad": "https://etherpad.openubmc.cn/p/infra", "email_list": "t@x.cn",
    "mid": "989583425", "m_mid": None, "join_url": "https://meeting.huaweicloud.com:36443/#/j/989583425",
    "is_record": True, "is_delete": False, "is_cycle": True, "is_private": False, "status": 0,
    "duration": 2, "duration_time": None, "cycle_start_date": "2026-12-14", "cycle_end_date": "2027-01-31",
    "cycle_start": "14:00", "cycle_end": "15:30", "cycle_type": "1", "cycle_interval": "2",
    "cycle_point": ["1"], "obs_data": [], "bili_data": [],
    "cycle_sub": [
        {"id": 172, "mid": "989583425", "sub_id": "ddf969d912714d44b9ed7b200a9d941d",
         "date": "2026-12-14", "start": "14:00", "end": "15:30", "meeting_id": 696, "status": 2},
        {"id": 173, "mid": "989583425", "sub_id": "ef5920cbd32e4b1693c3ae3a3aba63d0",
         "date": "2026-12-28", "start": "14:00", "end": "15:30", "meeting_id": 696, "status": 0},
    ],
}

NORMAL_MEETING = {
    "id": 697, "sponsor": "liuyujie", "group_name": "sig-hardware", "community": "openUBMC",
    "topic": "hardware-sig 2026年第二十三次例会", "platform": "WeLink", "date": "2026-12-14",
    "start": "19:00", "end": "20:30", "etherpad": "https://etherpad.openubmc.cn/p/hw", "mid": "988692072",
    "m_mid": None, "is_record": True, "is_delete": False, "is_cycle": False, "status": 2,
    "duration": 2, "duration_time": "19:00-20:30", "join_url": "https://x/y", "agenda": "a",
    "email_list": "h@x.cn", "obs_data": [], "bili_data": [], "cycle_sub": [],
}


class FakeApi(object):
    """记录调用并按脚本返回参会名单."""

    def __init__(self, responses=None, raises=None):
        self.responses = responses or {}
        self.raises = set(raises or [])
        self.calls = []

    def fetch_participants(self, meeting_id, community, sub_id=None):
        key = (str(meeting_id), sub_id)
        self.calls.append(key)
        if key in self.raises:
            raise Exception("Failed to fetch meetings: 400 - 系统数据延迟，会议状态已变化，请刷新后重试。")
        return {"code": 200, "msg": "success", "data": self.responses.get(key, [])}


class FakeService(object):
    def __init__(self):
        self.meetings = []
        self.participants = []

    def get_config(self, key, community=None):
        return 'obs.example.com'

    def bulk_upsert_meeting(self, meetings):
        self.meetings.append(list(meetings))

    def bulk_upsert_participants(self, participants):
        self.participants.append(list(participants))


def new_meetings(api, service=None, config=None):
    cfg = {'community': 'openUBMC', 'meeting_host': 'https://h',
           'meeting_info_url': '/inner/v1/meeting/meeting',
           'meeting_user_url': '/inner/v1/meeting/meeting/participants',
           'meeting_user': 'u', 'meeting_password': 'p'}
    cfg.update(config or {})
    m = Meetings.__new__(Meetings)          # 绕开 PgClient（不连库）
    m.config = cfg
    m.community = cfg['community']
    m.MeetingInfo = MeetingInfo
    m.Participants = Participants
    m.meeting_service = service or FakeService()
    m.meeting_api = api
    m.obs_video_domain = 'obs.example.com'
    return m


class OccurrencesForTest(unittest.TestCase):

    def test_normal_meeting_returns_self(self):
        self.assertEqual(MeetingInfo.occurrences_for(NORMAL_MEETING, DATE), [None])

    def test_cycle_parent_returns_only_matching_date(self):
        hits = MeetingInfo.occurrences_for(CYCLE_PARENT, DATE)
        self.assertEqual([h['id'] for h in hits], [172])
        self.assertEqual(MeetingInfo.occurrences_for(CYCLE_PARENT, '2026-12-28'), [CYCLE_PARENT['cycle_sub'][1]])
        self.assertEqual(MeetingInfo.occurrences_for(CYCLE_PARENT, '2027-01-01'), [])


class FromJsonTest(unittest.TestCase):

    def test_normal_row_keeps_legacy_uuid(self):
        row = MeetingInfo.from_json(NORMAL_MEETING, 'obs.example.com')
        self.assertEqual(row.uuid, '697_openUBMC')
        self.assertEqual(row.meeting_id, 697)
        self.assertIsNone(row.parent_meeting_id if hasattr(row, 'parent_meeting_id') else None)
        self.assertEqual(row.obs_url, 'https://obs.example.com/zh/video/sig-hardware/988692072/2026-12-14')

    def test_cycle_occurrence_row(self):
        occ = CYCLE_PARENT['cycle_sub'][0]
        row = MeetingInfo.from_json(CYCLE_PARENT, 'obs.example.com', occ)
        # cycle_sub[].id 与 meeting.id 同号不同表，期次主键必须用 父id:sub_id 复合键
        self.assertEqual(row.meeting_id, '696:ddf969d912714d44b9ed7b200a9d941d')
        self.assertEqual(row.uuid, '696:ddf969d912714d44b9ed7b200a9d941d_openUBMC')
        self.assertEqual(row.meeting_date, '2026-12-14')       # 父记录 date 为 null，取期次 date
        self.assertEqual((row.start, row.end), ('14:00', '15:30'))
        self.assertEqual(row.duration_time, '14:00-15:30')
        self.assertEqual(row.status, '2')                      # 期次自己的 status
        self.assertEqual(row.m_id, 696)                        # 借用 m_id 记父会议 id
        self.assertEqual(row.is_cycle, '1')
        self.assertEqual(row.topic, 'SIG Infra 会议')
        self.assertEqual(row.parent_meeting_id, 696)
        self.assertEqual(row.sub_id, 'ddf969d912714d44b9ed7b200a9d941d')
        self.assertEqual(row.obs_url, 'https://obs.example.com/zh/video/infrastructure/989583425/2026-12-14')
        import json as _json
        raw = _json.loads(row.raw_json)
        self.assertEqual(raw['parent_meeting_id'], 696)
        self.assertEqual(raw['sub_id'], 'ddf969d912714d44b9ed7b200a9d941d')
        self.assertTrue(raw['is_cycle'])

    def test_occurrence_ids_never_collide_with_real_meeting_ids(self):
        """不同父会议的同号期次、以及与真实 meeting.id=172 之间都不能撞主键."""
        a = MeetingInfo.from_json(CYCLE_PARENT, None, CYCLE_PARENT['cycle_sub'][0])
        b = MeetingInfo.from_json(dict(CYCLE_PARENT, id=662), None,
                                 dict(CYCLE_PARENT['cycle_sub'][0], id=172))
        real = MeetingInfo.from_json(dict(NORMAL_MEETING, id=172), None)
        self.assertNotEqual(a.meeting_id, b.meeting_id)
        self.assertNotIn(str(real.meeting_id), {a.meeting_id, b.meeting_id})

    def test_cycle_occurrence_falls_back_to_cycle_start(self):
        occ = dict(CYCLE_PARENT['cycle_sub'][0], start=None, end=None)
        row = MeetingInfo.from_json(CYCLE_PARENT, 'obs.example.com', occ)
        self.assertEqual((row.start, row.end), ('14:00', '15:30'))   # 取父的 cycle_start/cycle_end


class FetchParticipantsTest(unittest.TestCase):

    def test_cycle_uses_parent_id_with_sub_id_only(self):
        api = FakeApi({('696', 'ddf969d912714d44b9ed7b200a9d941d'): ['张三', '李四']})
        svc = FakeService()
        m = new_meetings(api, svc)
        row = MeetingInfo.from_json(CYCLE_PARENT, 'obs.example.com', CYCLE_PARENT['cycle_sub'][0])
        m.fetch_participants([row])
        # 只调一次，且必须是 父id + sub_id；绝不能用子记录自增 id 直取（会拿到别的真实会议的名单）
        self.assertEqual(api.calls, [('696', 'ddf969d912714d44b9ed7b200a9d941d')])
        self.assertEqual(len(svc.participants), 1)
        uuids = sorted(p.uuid for batch in svc.participants for p in batch)
        self.assertEqual(uuids, ['696:ddf969d912714d44b9ed7b200a9d941d_张三',
                                '696:ddf969d912714d44b9ed7b200a9d941d_李四'])

    def test_cycle_never_calls_participants_by_sub_instance_id(self):
        """即使子记录 id 能查到名单（实为另一场会议的），也不得被调用."""
        api = FakeApi({('696', 'ddf969d912714d44b9ed7b200a9d941d'): [], ('172', None): ['不属于这场会的人']})
        svc = FakeService()
        m = new_meetings(api, svc)
        row = MeetingInfo.from_json(CYCLE_PARENT, 'obs.example.com', CYCLE_PARENT['cycle_sub'][0])
        m.fetch_participants([row])
        self.assertEqual(api.calls, [('696', 'ddf969d912714d44b9ed7b200a9d941d')])
        self.assertEqual(svc.participants, [])

    def test_normal_meeting_uses_meeting_id_only(self):
        api = FakeApi({('697', None): ['A', 'A', 'B']})
        svc = FakeService()
        m = new_meetings(api, svc)
        row = MeetingInfo.from_json(NORMAL_MEETING, 'obs.example.com')
        m.fetch_participants([row])
        self.assertEqual(api.calls, [('697', None)])
        self.assertEqual(sorted(p.uuid for b in svc.participants for p in b), ['697_A', '697_B'])

    def test_one_failure_does_not_drop_others(self):
        api = FakeApi({('697', None): ['A', 'B']}, raises=[('698', None)])
        svc = FakeService()
        m = new_meetings(api, svc)
        normal = MeetingInfo.from_json(NORMAL_MEETING, 'obs.example.com')
        broken = dict(NORMAL_MEETING, id=698)
        broken = MeetingInfo.from_json(broken, 'obs.example.com')
        m.fetch_participants([broken, normal])          # 坏的一场排在前面
        self.assertEqual(sum(len(b) for b in svc.participants), 2)

    def test_removed_meeting_skipped(self):
        api = FakeApi({('697', None): ['A']})
        svc = FakeService()
        m = new_meetings(api, svc)
        deleted = dict(NORMAL_MEETING, is_delete=True)
        row = MeetingInfo.from_json(deleted, 'obs.example.com')
        self.assertEqual(row.is_removed, '1')
        m.fetch_participants([row])
        self.assertEqual(api.calls, [])
        self.assertEqual(svc.participants, [])

    def test_participants_committed_per_meeting(self):
        api = FakeApi({('697', None): ['A'], ('696', 'ddf969d912714d44b9ed7b200a9d941d'): ['B', 'C']})
        svc = FakeService()
        m = new_meetings(api, svc)
        rows = [MeetingInfo.from_json(NORMAL_MEETING, 'obs.example.com'),
                MeetingInfo.from_json(CYCLE_PARENT, 'obs.example.com', CYCLE_PARENT['cycle_sub'][0])]
        total = m.fetch_participants(rows)
        self.assertEqual(total, 3)
        self.assertEqual(len(svc.participants), 2)      # 逐场提交，不是攒到最后一次性写


if __name__ == '__main__':
    unittest.main()
