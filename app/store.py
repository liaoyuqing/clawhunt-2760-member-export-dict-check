"""Stubbed datastore for S2-CRM core objects (companies / contacts / tags / interactions).

The real S2-CRM service is not ready yet, so this module is the contract the
export feature is written against. Every table carries the platform-wide audit
columns required by the project conventions::

    id (UUID) / org_id / site_id / created_at / created_by / updated_at / deleted_at

Soft delete is modelled with deleted_at. Nothing here is ever physically
removed, which is exactly what makes AC1 / AC3 non-trivial: a naive count(*)
sees the two soft-deleted contacts, the export must not.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

BASE_TIME = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)

ORG_ID = "11111111-1111-4111-8111-111111111111"
SITE_ID = "22222222-2222-4222-8222-222222222222"


def _uuid(n: int) -> str:
    return str(uuid.UUID(int=n))


def _ts(minutes: int) -> datetime:
    return BASE_TIME + timedelta(minutes=minutes)


@dataclass
class Company:
    id: str
    org_id: str
    site_id: str
    created_at: datetime
    created_by: str
    updated_at: datetime
    deleted_at: datetime | None
    name: str
    unified_social_credit_code: str
    industry: str
    member_level: str
    city: str
    remark: str
    contact_count: int
    interaction_count: int


@dataclass
class Contact:
    id: str
    org_id: str
    site_id: str
    created_at: datetime
    created_by: str
    updated_at: datetime
    deleted_at: datetime | None
    company_id: str
    name: str
    title: str
    phone: str
    email: str
    wechat: str
    is_primary: bool
    remark: str


@dataclass
class Tag:
    id: str
    org_id: str
    site_id: str
    created_at: datetime
    created_by: str
    updated_at: datetime
    deleted_at: datetime | None
    name: str
    category: str
    color: str
    company_count: int


@dataclass
class Interaction:
    id: str
    org_id: str
    site_id: str
    created_at: datetime
    created_by: str
    updated_at: datetime
    deleted_at: datetime | None
    company_id: str
    contact_id: str
    channel: str
    subject: str
    occurred_at: datetime
    duration_minutes: int
    summary: str


@dataclass
class Account:
    username: str
    display_name: str
    role: str
    org_id: str
    site_id: str


@dataclass
class ExportJob:
    job_id: str
    export_id: str
    account: str
    scope: str
    status: str
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    row_counts: dict[str, int] = field(default_factory=dict)
    error: str | None = None


# 100 member companies, 12 tag definitions, 4 interactions per company.
COMPANY_COUNT = 100
# 3 contacts per company, of which 2 are soft deleted -> 298 live + 2 deleted.
CONTACTS_PER_COMPANY = 3
SOFT_DELETED_CONTACT_COUNT = 2
INTERACTIONS_PER_COMPANY = 4
TAG_COUNT = 12


def build_baseline() -> dict[str, Any]:
    """Return the baseline scenario: 100 companies, 12 tags, 400 interactions,
    and exactly two soft-deleted contacts hidden inside the contact table."""

    companies: list[Company] = []
    contacts: list[Contact] = []
    tags: list[Tag] = []
    interactions: list[Interaction] = []

    industries = ["智能制造", "生物医药", "现代物流", "数字经济", "绿色能源"]
    levels = ["gold", "silver", "bronze"]
    cities = ["示例市", "样例市", "演示市"]
    channels = ["visit", "phone", "wechat", "email"]

    for c in range(COMPANY_COUNT):
        company_id = _uuid(1000 + c)
        companies.append(
            Company(
                id=company_id,
                org_id=ORG_ID,
                site_id=SITE_ID,
                created_at=_ts(60 * c),
                created_by="admin@member-space.test",
                updated_at=_ts(60 * c + 5),
                deleted_at=None,
                name=f"示例会员企业{c + 1:03d}",
                unified_social_credit_code=f"91{c + 1:016d}",
                industry=industries[c % len(industries)],
                member_level=levels[c % len(levels)],
                city=cities[c % len(cities)],
                # A remark carrying an embedded line break: the only way a CSV
                # reader and a naive line split disagree. AC1 depends on this.
                remark="年度续约\n待补充联系人" if c % 7 == 0 else "",
                contact_count=CONTACTS_PER_COMPANY,
                interaction_count=INTERACTIONS_PER_COMPANY,
            )
        )

        for k in range(CONTACTS_PER_COMPANY):
            idx = c * CONTACTS_PER_COMPANY + k
            contacts.append(
                Contact(
                    id=_uuid(100000 + idx),
                    org_id=ORG_ID,
                    site_id=SITE_ID,
                    created_at=_ts(60 * c + k),
                    created_by="sales@member-space.test",
                    updated_at=_ts(60 * c + k + 1),
                    deleted_at=None,
                    company_id=company_id,
                    name=f"示例联系人{idx + 1:04d}",
                    title=["总经理", "采购负责人", "技术总监"][k % 3],
                    phone="1380013" + f"{idx:04d}",
                    email=f"contact{idx + 1:04d}@example.test",
                    wechat=f"wx_demo_{idx + 1:04d}",
                    is_primary=(k == 0),
                    remark="",
                )
            )

        for i in range(INTERACTIONS_PER_COMPANY):
            idx = c * INTERACTIONS_PER_COMPANY + i
            interactions.append(
                Interaction(
                    id=_uuid(900000 + idx),
                    org_id=ORG_ID,
                    site_id=SITE_ID,
                    created_at=_ts(60 * c + i),
                    created_by="sales@member-space.test",
                    updated_at=_ts(60 * c + i + 1),
                    deleted_at=None,
                    company_id=company_id,
                    contact_id=contacts[c * CONTACTS_PER_COMPANY].id,
                    channel=channels[i % len(channels)],
                    subject=f"例行拜访 {idx + 1:04d}",
                    occurred_at=_ts(60 * c + i),
                    duration_minutes=30 + 15 * i,
                    summary="沟通园区入驻与资源对接需求，\n已约定下次回访。",
                )
            )

    for t in range(TAG_COUNT):
        tags.append(
            Tag(
                id=_uuid(500000 + t),
                org_id=ORG_ID,
                site_id=SITE_ID,
                created_at=_ts(t),
                created_by="admin@member-space.test",
                updated_at=_ts(t + 1),
                deleted_at=None,
                name=f"标签{t + 1:02d}",
                category=["行业", "级别", "区域"][t % 3],
                color=["#1F6FEB", "#2DA44E", "#BF8700"][t % 3],
                company_count=COMPANY_COUNT // TAG_COUNT,
            )
        )

    # Exactly two soft-deleted contacts, spread over two different companies so
    # that a per-company filter bug cannot hide them both in the same place.
    deleted_targets = [contacts[7], contacts[CONTACTS_PER_COMPANY * 41 + 2]]
    for contact in deleted_targets:
        contact.deleted_at = _ts(60 * 90)
        contact.updated_at = _ts(60 * 90)

    return {
        "companies": companies,
        "contacts": contacts,
        "tags": tags,
        "interactions": interactions,
        "soft_deleted_contacts": deleted_targets,
    }


ACCOUNTS: dict[str, Account] = {
    "admin@member-space.test": Account(
        username="admin@member-space.test",
        display_name="平台管理员",
        role="org_admin",
        org_id=ORG_ID,
        site_id=SITE_ID,
    ),
    "manager@member-space.test": Account(
        username="manager@member-space.test",
        display_name="会员经理",
        role="member_manager",
        org_id=ORG_ID,
        site_id=SITE_ID,
    ),
    "viewer@member-space.test": Account(
        username="viewer@member-space.test",
        display_name="只读访客",
        role="viewer",
        org_id=ORG_ID,
        site_id=SITE_ID,
    ),
}
