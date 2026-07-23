from pathlib import Path

from django.test import TestCase

from fuel_router_app.models import FuelStation
from fuel_router_app.route_optimizer import RouteOptimizer


class FuelStationImportTests(TestCase):
    def test_load_station_data_from_csv_creates_records(self):
        csv_path = Path(__file__).resolve().parent.parent / 'fuel-prices.csv'

        optimizer = RouteOptimizer()
        created_count = optimizer.load_station_data_from_csv(csv_path, geocode=False)

        self.assertGreater(created_count, 0)
        self.assertTrue(FuelStation.objects.filter(opis_id=7).exists())
