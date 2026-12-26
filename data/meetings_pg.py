#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Copyright 2025 The community Authors.
# A-Tune is licensed under the Mulan PSL v2.
# You can use this software according to the terms and conditions of the Mulan PSL v2.
# You may obtain a copy of Mulan PSL v2 at:
#     http://license.coscl.org.cn/MulanPSL2
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY OR FIT FOR A PARTICULAR
# PURPOSE.
# See the Mulan PSL v2 for more details.
# Create: 2025
#
import requests
import base64
import json
import pytz
from datetime import datetime, timedelta
from sqlalchemy import create_engine, Column, String, DateTime, pool
from sqlalchemy.orm import sessionmaker, Session, declarative_base
import urllib3
urllib3.disable_warnings()

# ==========================
# 数据库连接管理 (Database Client)
# ==========================
class PgClient(object):
    def __init__(self, config):
        self.config = config
        self.pg_host = config.get('pg_host')
        self.pg_dbname = config.get('pg_dbname')
        self.pg_user = config.get('pg_user')
        self.pg_password = config.get('pg_password')

        # 构建连接字符串
        self.db_url = f"postgresql+psycopg2://{self.pg_user}:{self.pg_password}@{self.pg_host}/{self.pg_dbname}"

        # 初始化数据库引擎和会话工厂
        self.engine = create_engine(
              self.db_url,
              poolclass=pool.QueuePool,
              pool_size=5,
              max_overflow=2,
              pool_recycle=3600,  # 每小时重建连接，避免超时
              pool_pre_ping=True  # 自动检测断开连接
          )
        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)

    def get_session(self):
        """
        return one new sqlalchemy session.
        """
        return self.SessionLocal()

    def refresh_pool(self):
        """
        刷新连接池，关闭所有旧连接，用于长时间等待后重新建立连接.
        在程序长时间sleep后，SSL连接可能被服务器关闭，需要刷新连接池。
        """
        self.engine.dispose()  # 关闭所有连接池中的连接
        # 下次使用时会自动创建新连接

# ==========================
# 数据库模型 (Model)
# ==========================
Base = declarative_base()

def get_meeting_model(table_name):
    class MeetingInfo(Base):
        __tablename__ = table_name
        uuid = Column(String,primary_key=True,index=True)
        meeting_id = Column(String,nullable=False)
        sponsor = Column(String,nullable=False)
        sig_name = Column(String,nullable=False)
        community = Column(String,nullable=False)
        topic = Column(String,nullable=False)
        created_at = Column(String,nullable=False)
        start = Column(String,nullable=False)
        end = Column(String,nullable=False)
        etherpad = Column(String,nullable=False)
        email_list = Column(String)
        mid = Column(String)
        join_url = Column(String,nullable=False)
        agenda = Column(String)
        is_removed = Column(String,nullable=False)
        m_id = Column(String)
        platform = Column(String)
        meeting_date = Column(String)
        create_time = Column(String)
        is_private = Column(String)
        is_record = Column(String)
        record_platform = Column(String)
        replay_url = Column(String)
        obs_url = Column(String)
        duration = Column(String)
        duration_time = Column(String)
        status = Column(String)
        is_cycle = Column(String)
        cycle_start_date = Column(String)
        cycle_end_date = Column(String)
        cycle_start = Column(String)
        cycle_end = Column(String)
        cycle_type = Column(String)
        cycle_interval = Column(String)
        cycle_point = Column(String)
        cycle_sub = Column(String)
        raw_json = Column(String)

        @staticmethod
        def _to_str(value):
            if value is None:
                return None
            if isinstance(value, (list, dict, bool)):
                return json.dumps(value, ensure_ascii=False)
            return str(value)

        @classmethod
        def occurrences_for(cls, json_data: dict, date_str: str):
            """列出某次列表查询（date_str）应当为这条返回记录生成的会议行.

            - 普通会议：返回 [None]，按原逻辑生成一行。
            - 周期性会议：父记录 date 为 null，真实召开在 cycle_sub[] 里；只返回 date_str 命中的期次，
              父记录本身不再落库（date 为空挂不到任何一天，会污染按日聚合且参会恒空）。
            """
            if json_data.get('is_cycle') is True:
                return [s for s in (json_data.get('cycle_sub') or []) if s.get('date') == date_str]
            return [None]

        @classmethod
        def from_json(cls, json_data: dict, obs_domain=None, occurrence=None):
            # 动态生成主键 UUID
            parent_id = json_data.get('id')
            community = json_data.get('community')
            if occurrence:
                # 周期会议的一期：cycle_sub[].id 是该子表自增主键，与 meeting.id 属于不同表却同号，
                # 直接当 meeting_id 用会与真实会议串号，因此用 父id:sub_id 复合键保证唯一且不与任何会议 id 冲突。
                meeting_id = f"{parent_id}:{occurrence.get('sub_id') or occurrence.get('id')}"
                meeting_date = occurrence.get('date')
                start = occurrence.get('start') or json_data.get('cycle_start')
                end = occurrence.get('end') or json_data.get('cycle_end')
                status = occurrence.get('status')
                duration_time = f"{start}-{end}" if start and end else json_data.get('duration_time')
                uuid = f"{meeting_id}_{community}"
                m_id = parent_id          # 周期性会议原 m_mid 恒为 null，借该列保存父会议 id
                topic = occurrence.get('topic') or json_data.get('topic')
            else:
                meeting_id = parent_id
                meeting_date = json_data.get('date')
                start = json_data.get('start')
                end = json_data.get('end')
                status = json_data.get('status')
                duration_time = json_data.get('duration_time')
                uuid = f"{meeting_id}_{community}"
                m_id = json_data.get('m_mid')
                topic = json_data.get('topic')
            # 录制信息: bili_data 有回放链接则平台为 bili, 否则 is_record 为真则存 OBS
            bili_urls = [b.get('replay_url') for b in (json_data.get('bili_data') or []) if b.get('replay_url')]
            is_record = json_data.get('is_record') is True
            record_platform = 'bili' if bili_urls else ('obs' if is_record else None)
            replay_url = json.dumps(bili_urls, ensure_ascii=False) if bili_urls else None
            group_name = json_data.get('group_name')
            mid = json_data.get('mid')
            obs_url = None
            if is_record and obs_domain and group_name and mid and meeting_date:
                obs_url = f"https://{obs_domain}/zh/video/{group_name}/{mid}/{meeting_date}"
            # 返回 会议 对象
            obj = cls(
                uuid=uuid,
                meeting_id=meeting_id,
                sponsor=json_data.get('sponsor'),
                sig_name=group_name,
                community=community,
                topic=topic,
                created_at=datetime.strptime(meeting_date, '%Y-%m-%d') if meeting_date else None,
                start=start,
                end=end,
                etherpad=json_data.get('etherpad'),
                email_list=json_data.get('email_list'),
                mid=mid,
                join_url=json_data.get('join_url'),
                agenda=json_data.get('agenda'),
                is_removed="1" if json_data.get('is_delete') is True else None ,
                m_id=m_id,
                platform=json_data.get('platform'),
                meeting_date=meeting_date,
                create_time=json_data.get('create_time'),
                is_private="1" if json_data.get('is_private') is True else None,
                is_record="1" if is_record else None,
                record_platform=record_platform,
                replay_url=replay_url,
                obs_url=obs_url,
                duration=cls._to_str(json_data.get('duration')),
                duration_time=duration_time,
                status=cls._to_str(status),
                is_cycle="1" if json_data.get('is_cycle') is True else None,
                cycle_start_date=cls._to_str(json_data.get('cycle_start_date')),
                cycle_end_date=cls._to_str(json_data.get('cycle_end_date')),
                cycle_start=cls._to_str(json_data.get('cycle_start')),
                cycle_end=cls._to_str(json_data.get('cycle_end')),
                cycle_type=cls._to_str(json_data.get('cycle_type')),
                cycle_interval=cls._to_str(json_data.get('cycle_interval')),
                cycle_point=cls._to_str(json_data.get('cycle_point')),
                cycle_sub=cls._to_str(json_data.get('cycle_sub')),
                raw_json=json.dumps(cls._merged_json(json_data, occurrence), ensure_ascii=False)
            )
            if occurrence:
                # 非列属性：仅用于取参会，不落库
                obj.parent_meeting_id = parent_id
                obj.sub_id = occurrence.get('sub_id')
            return obj

        @staticmethod
        def _merged_json(json_data: dict, occurrence=None):
            """周期会议期次行的 raw_json：父字段打底 + 期次字段覆盖 + 保留父/子关联信息."""
            if not occurrence:
                return json_data
            merged = dict(json_data)
            merged.update(occurrence)
            merged['parent_meeting_id'] = json_data.get('id')
            merged['is_cycle'] = True
            return merged
    return MeetingInfo

def get_participant_model(table_name):
    class Participants(Base):
        __tablename__ = table_name
        uuid = Column(String, primary_key=True, index=True)
        meeting_id = Column(String, nullable=False)
        user_name = Column(String, nullable=False)

        @classmethod
        def from_meeting(cls, meeting_id, user_name):
            # 动态生成主键 UUID
            uuid = f"{meeting_id}_{user_name}"
            # 返回 参会者对象
            return cls(
                uuid=uuid,
                meeting_id=meeting_id,
                user_name=user_name
            )
    return Participants

class SysKvConfig(Base):
    """通用KV配置表，community为空的行作为全局默认值."""
    __tablename__ = 'sys_kv_config'
    uuid = Column(String, primary_key=True, index=True)
    community = Column(String)
    config_key = Column(String, nullable=False)
    config_value = Column(String)
# ==========================
# 服务类 (Service)
# ==========================
class MeetingService:
    """
    会议服务类，负责处理与会议相关的业务逻辑.
    """
    def __init__(self, pg_client):
        self.pg_client = pg_client

    def bulk_upsert_meeting(self, meetings):
        """
        批量插入或更新会议数据.
        """
        with self.pg_client.get_session() as session:
            try:
                for meeting in meetings:
                    session.merge(meeting)
                # 提交事务
                session.commit()
            except Exception as e:
                session.rollback()
                print(f"Error bulk upserting users: {e}")

    def bulk_upsert_participants(self, participants):
        """
        批量插入或更新参会者数据.
        """
        with self.pg_client.get_session() as session:
            try:
                for participant in participants:
                    session.merge(participant)
                # 提交事务
                session.commit()
            except Exception as e:
                session.rollback()
                print(f"Error bulk upserting users: {e}")

    def get_config(self, key, community=None):
        """
        读取KV配置: 优先社区级配置, 其次全局默认(community为空).
        """
        with self.pg_client.get_session() as session:
            try:
                rows = session.query(SysKvConfig).filter(SysKvConfig.config_key == key).all()
            except Exception as e:
                session.rollback()
                print(f"Error reading config {key}: {e}")
                return None
        if community:
            c = community.lower()
            for row in rows:
                if row.community and row.community.lower() == c:
                    return row.config_value
        for row in rows:
            if not row.community:
                return row.config_value
        return None

# ==========================
# 第三方接口模拟 (ThirdPart)
# ==========================
class MeetingApi:
    """
    第三方接口客户端，用于获取会议数据
    """
    def __init__(self, config=None):
        self.config = config
        self.meeting_host = config.get('meeting_host')
        self.meeting_info_url = config.get('meeting_info_url')
        self.meeting_user_url = config.get('meeting_user_url')
        self.meeting_user = config.get('meeting_user')
        self.meeting_password = config.get('meeting_password')

    def encode_credentials(self, username, password):
        """Encode credentials to Base64 format suitable for HTTP Basic Authentication."""
        auth_string = f"{username}:{password}"
        encoded_auth_string = base64.b64encode(auth_string.encode('utf-8')).decode('utf-8')
        return encoded_auth_string

    def call_api(self, url):
        """
        调用第三方接口获取会议数据.
        """
        encoded_auth_string = self.encode_credentials(self.meeting_user, self.meeting_password)
        # 构建请求头
        headers = {
            'Authorization': f'Basic {encoded_auth_string}'
        }
        response = requests.get(url, headers=headers, verify=False)
        if response.status_code == 200:
            return response.json()  # 假设返回的是 JSON 格式的订单数据
        else:
            raise Exception(f"Failed to fetch meetings: {response.status_code} - {response.text}")

    def fetch_meeting_list(self, date_str, community):
        url = f"{self.meeting_host}{self.meeting_info_url}?date={date_str}&community={community}"
        return self.call_api(url)

    def fetch_participants(self, meeting_id, community, sub_id=None):
        """取参会名单.

        周期性会议必须带上子会议 sub_id（服务侧约定）：
            GET {participants_url}/{id}/?sub_id={sub_id}&community={c}
        不带 sub_id 时返回的是父会议维度的名单，按期次会拿到错的人或拿不到人.
        """
        if sub_id:
            url = f"{self.meeting_host}{self.meeting_user_url}/{meeting_id}/?sub_id={sub_id}&community={community}"
        else:
            url = f"{self.meeting_host}{self.meeting_user_url}/{meeting_id}?community={community}"
        return self.call_api(url)

# ==========================
# 业务逻辑 (Business Logic)
# =========================
class Meetings(object):
    def __init__(self, config=None):
        self.config = config
        self.community = config.get('community')
        self.tz = pytz.timezone('Asia/Shanghai')

        self.MeetingInfo = get_meeting_model(f"fact_{self.community.lower()}_meeting_info")
        self.Participants = get_participant_model(f"fact_{self.community.lower()}_meeting_participants")

        self.pg_client = PgClient(self.config)
        self.meeting_service = MeetingService(self.pg_client)
        self.meeting_api = MeetingApi(self.config)

    def run(self, from_time):
        print("*** Meetings collection start ***")
        # 刷新连接池，避免长时间sleep后SSL连接被关闭
        self.pg_client.refresh_pool()
        self.fetch_meeting(from_time)

    def fetch_meeting(self, from_time=None):
        # obs_video_domain 存于 sys_kv_config, 每轮采集现查, 改库即生效
        self.obs_video_domain = self.meeting_service.get_config('obs_video_domain', self.community)
        now = datetime.now(tz=self.tz)
        start_date = now
        if from_time is not None:
            start_date = datetime.strptime(from_time, '%Y%m%d').replace(tzinfo=self.tz)

        current_date = start_date
        while current_date <= now:
            date_str = current_date.strftime('%Y-%m-%d')
            meeting_json = self.meeting_api.fetch_meeting_list(date_str, self.community)
            meeting_arr = []
            if meeting_json.get('data', []):
                for obj in meeting_json['data']:
                    occurrences = self.MeetingInfo.occurrences_for(obj, date_str)
                    if obj.get('is_cycle') is True and not occurrences:
                        print(f"[DEBUG] SKIP parent meeting_id={obj.get('id')} "
                              f"because no cycle_sub on {date_str}")
                        continue
                    for occurrence in occurrences:
                        meeting = self.MeetingInfo.from_json(obj, self.obs_video_domain, occurrence)
                        print(f"[DEBUG] meeting_id={meeting.meeting_id}, is_removed={meeting.is_removed!r}, "
                              f"raw_is_delete={obj.get('is_delete')!r}, "
                              f"cycle={'Y' if occurrence else 'N'}, parent={getattr(meeting, 'parent_meeting_id', '-')}")
                        meeting_arr.append(meeting)
                self.meeting_service.bulk_upsert_meeting(meeting_arr)
            if meeting_arr:
                self.fetch_participants(meeting_arr)
            print(f"fetch {current_date} meeting info success! count: {len(meeting_arr)}")
            current_date += timedelta(days=1)

    def _participant_attempts(self, meeting):
        """返回 [(取法标签, callable)].

        周期会议期次只能用「父id + sub_id」：`cycle_sub[].id` 是子记录表主键，与 meeting 表 id 同号但不同表，
        调 /participants/{cycle_sub.id} 会取到另一场真实会议的参会名单（实测已踩到），故不作为兜底路径.
        """
        parent_id = getattr(meeting, 'parent_meeting_id', None)
        sub_id = getattr(meeting, 'sub_id', None)
        if parent_id and sub_id:
            return [('sub_id',
                     lambda: self.meeting_api.fetch_participants(parent_id, meeting.community, sub_id=sub_id))]
        return [('meeting', lambda: self.meeting_api.fetch_participants(meeting.meeting_id, meeting.community))]

    def fetch_participants(self, meetings):
        """逐场取参会并即时落库：单场接口异常只跳过该场，不再丢弃整批.

        旧实现把 bulk_upsert_participants 放在循环结束后统一提交，任一场 raise 会让
        本轮已取到的全部参会丢失，且异常会冒到 George 直接崩进程.
        """
        total = 0
        for meeting in meetings:
            if meeting.is_removed is not None:
                print(f"[DEBUG] SKIPPED meeting_id={meeting.meeting_id} because is_removed={meeting.is_removed!r}")
                continue
            names, via = [], '-'
            for label, call in self._participant_attempts(meeting):
                try:
                    data = call().get('data') or []
                except Exception as e:
                    print(f"[WARN] participants meeting_id={meeting.meeting_id} via={label} failed: {str(e)[:150]}")
                    continue
                if data:
                    names, via = sorted(set(data)), label
                    break
            rows = [self.Participants.from_meeting(meeting.meeting_id, name) for name in names]
            if rows:
                self.meeting_service.bulk_upsert_participants(rows)
            total += len(rows)
            print(f"fetch meeting {meeting.meeting_id} participants via={via} count: {len(rows)}")
        return total
