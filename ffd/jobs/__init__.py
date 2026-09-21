"""Job / class domain — mobile boot section 5 (BE) + Android section 6 (LE).

``parser``      raw records + ``decode_job_body`` (flat dict for tabs/bakes)
``derive``      level-table x job-percent stat derivation (zero job level)
``progression`` AP -> job level -> learned abilities -> slots -> battle commands
                (executable reference of the Android engine; spec in
                docs/formats/job_progression.md)
"""

from .parser import parse_jobs_mobile, parse_jobs_android, decode_job_body
from .progression import (JobRecord, LearnEntry, AbilityDef, CommandDef, MemberProgress,
                          decode_job_record, parse_job_records, parse_ability_defs,
                          parse_command_defs, add_ap, is_member_add_ap_enable, slot_capacity)

__all__ = ["parse_jobs_mobile", "parse_jobs_android", "decode_job_body", "JobRecord",
           "LearnEntry", "AbilityDef", "CommandDef", "MemberProgress", "decode_job_record",
           "parse_job_records", "parse_ability_defs", "parse_command_defs", "add_ap",
           "is_member_add_ap_enable", "slot_capacity"]
