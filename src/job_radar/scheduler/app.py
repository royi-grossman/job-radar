"""The Celery app the workers and Beat start with: ``celery -A job_radar.scheduler.app``."""

from job_radar.scheduler.timetable import ScheduleSettings, make_celery

app = make_celery(ScheduleSettings.from_env())
