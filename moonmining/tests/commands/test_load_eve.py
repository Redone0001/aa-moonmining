from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase
from eveuniverse.models import EveType

from moonmining.constants import EveCategoryId
from moonmining.management.commands import moonmining_load_eve


class TestLoadEve(SimpleTestCase):
    @patch.object(moonmining_load_eve, "get_input", return_value="y")
    @patch.object(moonmining_load_eve.EveOreType.objects, "count", return_value=0)
    @patch.object(moonmining_load_eve.update_or_create_eve_object, "delay")
    def test_ore_preload_requests_dogma_and_reprocessing_materials(
        self, enqueue, _count, _input
    ):
        call_command("moonmining_load_eve", stdout=StringIO())
        enqueue.assert_called_once_with(
            model_name="EveCategory",
            id=EveCategoryId.ASTEROID.value,
            include_children=True,
            enabled_sections=[EveType.Section.DOGMAS, EveType.Section.TYPE_MATERIALS],
        )
