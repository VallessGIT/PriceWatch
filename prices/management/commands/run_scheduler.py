import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from prices.services import recover_interrupted, tick, worker_lock
from prices.worker_http import serve

logger = logging.getLogger(__name__)


def safe_tick():
    close_old_connections()
    try:
        tick()
    except Exception:
        logger.exception('Ошибка цикла планировщика; следующая попытка через 5 секунд.')
    finally:
        close_old_connections()


class Command(BaseCommand):
    help = 'Обработка расписаний и очереди заданий через APScheduler.'

    def handle(self, *args, **options):
        try:
            with worker_lock(), serve():
                recovered = recover_interrupted()
                self.stdout.write(f'Планировщик запущен. Прерванных заданий {recovered}.')
                scheduler = BlockingScheduler(timezone='Europe/Moscow')
                scheduler.add_job(
                    safe_tick,
                    'interval',
                    seconds=5,
                    id='database_queue',
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=60,
                )
                try:
                    scheduler.start()
                except (KeyboardInterrupt, SystemExit):
                    pass
                finally:
                    if scheduler.running:
                        scheduler.shutdown(wait=True)
        except (RuntimeError, OSError) as error:
            raise CommandError(str(error)) from error
