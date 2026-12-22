import datetime as dt
import json

from django.core.cache import cache
from django.http import JsonResponse
from django.test import TestCase

from app_utils.testing import response_text


def json_response_to_python_2(response: JsonResponse, data_key="data") -> object:
    """Convert JSON response into Python object."""
    data = json.loads(response_text(response))
    return data[data_key]


def json_response_to_dict_2(response: JsonResponse, key="id", data_key="data") -> dict:
    """Convert JSON response into dict by given key."""
    return {x[key]: x for x in json_response_to_python_2(response, data_key)}


def datetime_to_ldap(my_dt: dt.datetime) -> int:
    """Return integer EVE file time ticks, preserving microseconds in JSON."""
    epoch = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)
    return ((my_dt - epoch) // dt.timedelta(microseconds=1)) * 10


class TestCaseWithClearCache(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cache.clear()
