import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from .models import City, District, State, Taluka

User = get_user_model()


class LocationHierarchyTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email="admin@example.com", password="pass", role=User.Role.ADMIN)
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def test_load_india_locations_csv_and_search_api(self):
        # Seed old data to verify it gets deleted and IDs reset
        old_state = State.objects.create(name="OldState", code="OS")
        City.objects.create(name="OldCity", state=old_state)

        csv_content = (
            "id,pincode,office_name,locality,office_type,office_type_label,is_delivery,"
            "taluka_id,taluka_name,district_id,district_name,state_id,state_name,"
            "head_office,division,region,circle,latitude,longitude\n"
            "1,110001,Baroda House SO,Baroda House,PO,Sub office,No,2303,New Delhi,158,New Delhi,8,Delhi,"
            "Indraprastha,New Delhi Central Division,DivReportingCircle,Delhi Circle,28.617417,77.212917\n"
            "2,411001,Pune HO,Pune Camp,HO,Head office,Yes,, ,200,Pune,27,Maharashtra,"
            "Pune,Pune City Division,Pune Region,Maharashtra Circle,18.520430,73.856744\n"
        )
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8") as tmp:
            tmp.write(csv_content)
            tmp_path = tmp.name

        try:
            call_command("load_india_locations", file=tmp_path)
        finally:
            Path(tmp_path).unlink(missing_ok=True)

        self.assertFalse(State.objects.filter(name="OldState").exists())
        self.assertEqual(State.objects.count(), 2)
        self.assertEqual(District.objects.count(), 2)
        self.assertEqual(Taluka.objects.count(), 1)  # Pune row had blank taluka_name
        self.assertEqual(City.objects.count(), 2)

        pune_city = City.objects.get(name="Pune Camp")
        self.assertIsNone(pune_city.taluka)
        self.assertEqual(pune_city.pincode, "411001")
        self.assertEqual(pune_city.office_name, "Pune HO")

        # Search by pincode
        res = self.client.post("/api/v1/catalog/locations/search/", {"pincode": "411001"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["count"], 1)
        self.assertEqual(res.data["results"][0]["name"], "Pune Camp")

        # Search by city
        res = self.client.post("/api/v1/catalog/locations/search/", {"city": "Baroda"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["count"], 1)
        self.assertEqual(res.data["results"][0]["taluka"]["name"], "New Delhi")

    def test_admin_district_taluka_crud_and_toggle(self):
        state = State.objects.create(name="Maharashtra", code="MH")

        # Create district
        res = self.client.post("/api/v1/admin/catalog/districts/create/", {"name": "Pune", "state_id": state.pk}, format="json")
        self.assertEqual(res.status_code, 201)
        district_id = res.data["id"]

        # Update district
        res = self.client.post("/api/v1/admin/catalog/districts/update/", {"id": district_id, "name": "Pune District"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["name"], "Pune District")

        # Deactivate & reactivate district
        res = self.client.post("/api/v1/admin/catalog/districts/deactivate/", {"id": district_id}, format="json")
        self.assertFalse(res.data["is_active"])
        res = self.client.post("/api/v1/admin/catalog/districts/reactivate/", {"id": district_id}, format="json")
        self.assertTrue(res.data["is_active"])

        # Create, update, deactivate, reactivate taluka
        res = self.client.post("/api/v1/admin/catalog/talukas/create/", {"name": "Haveli", "district_id": district_id}, format="json")
        self.assertEqual(res.status_code, 201)
        taluka_id = res.data["id"]

        res = self.client.post("/api/v1/admin/catalog/talukas/deactivate/", {"id": taluka_id}, format="json")
        self.assertFalse(res.data["is_active"])
        res = self.client.post("/api/v1/admin/catalog/talukas/reactivate/", {"id": taluka_id}, format="json")
        self.assertTrue(res.data["is_active"])
