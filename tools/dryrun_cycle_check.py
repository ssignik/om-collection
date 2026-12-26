import sys, json
sys.path.insert(0, '/tmp/ut')
from configparser import ConfigParser
from data.meetings_pg import Meetings, MeetingApi, get_meeting_model, get_participant_model

cp = ConfigParser(); cp.read('/opt/config/config.ini', 'UTF-8')
cfg = dict(cp.items('general'))
for s in cp.sections():
    if s != 'general':
        cfg.update(dict(cp.items(s)))
low = cfg['community'].lower()
WINDOW = sys.argv[1] if len(sys.argv) > 1 else '20261101'


class Rec(object):
    """只记账不落库：替代 MeetingService，保证整个流程零写入。"""

    def __init__(self):
        self.meetings, self.parts = [], []

    def get_config(self, key, community=None):
        return 'www.openubmc.cn' if key == 'obs_video_domain' else None

    def bulk_upsert_meeting(self, rows):
        self.meetings.extend(rows)

    def bulk_upsert_participants(self, rows):
        self.parts.extend(rows)


import pytz
m = Meetings.__new__(Meetings)
m.tz = pytz.timezone('Asia/Shanghai')
m.config = cfg
m.community = cfg['community']
m.MeetingInfo = get_meeting_model('dry_meeting_info')
m.Participants = get_participant_model('dry_meeting_participants')
m.meeting_service = Rec()
m.meeting_api = MeetingApi(cfg)

print(f'DRY-RUN 只读核查（不连库、不写库）窗口 {WINDOW} -> 今天')
m.fetch_meeting(WINDOW)

rows = m.meeting_service.meetings
cyc = [r for r in rows if getattr(r, 'sub_id', None)]
norm = [r for r in rows if not getattr(r, 'sub_id', None)]
print('\n===== 结构校验 =====')
print(f"生成会议行 {len(rows)}：普通 {len(norm)}，周期会议期次 {len(cyc)}")
print(f"落库参会行（内存记账）{len(m.meeting_service.parts)}")
print(f"meeting_date 为空 = {len([r for r in rows if not r.meeting_date])} （应为 0）")
print(f"uuid 重复 = {len(rows) - len({r.uuid for r in rows})} （应为 0）")
print(f"父记录被重复落库 = {len([r for r in norm if str(r.meeting_id) in {str(getattr(x,'parent_meeting_id','')) for x in cyc}])} （应为 0）")

print('\n===== 周期期次参会取数核对（只用 父id+sub_id）=====')
print('校验点：同一父会议不同期次的名单应不同；且不等于不带 sub_id 的父级聚合名单')
agg = {}
hit = 0
for r in cyc:
    try:
        p = (m.meeting_api.fetch_participants(r.parent_meeting_id, r.community, sub_id=r.sub_id).get('data') or [])
    except Exception as e:
        p = f'ERR:{str(e)[:60]}'
    if r.parent_meeting_id not in agg:
        try:
            agg[r.parent_meeting_id] = (m.meeting_api.fetch_participants(
                r.parent_meeting_id, r.community).get('data') or [])
        except Exception:
            agg[r.parent_meeting_id] = []
    n = len(set(p)) if isinstance(p, list) else p
    if isinstance(n, int) and n:
        hit += 1
    print(f"  父={r.parent_meeting_id} 期次={r.meeting_date} meeting_id={r.meeting_id} "
          f"| sub_id名单={n} | 父级聚合={len(set(agg[r.parent_meeting_id]))}")
print(f"  期次行合计 {len(cyc)}，按 父id+sub_id 取到名单的 {hit} 期")

print('\n===== 期次行样例 =====')
for r in cyc[-10:]:
    print(f"  uuid={r.uuid} meeting_id={r.meeting_id} m_id(父)={r.m_id} date={r.meeting_date} "
          f"{r.start}-{r.end} status={r.status} obs={'Y' if r.obs_url else 'N'}")
