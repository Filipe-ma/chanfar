from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook
from rest_framework.test import APITestCase

from accounts.models import Company, User

from .models import Product
from .spreadsheet import COLUMNS

URL = "/api/inventory/products/"


def excel(*rows):
    book = Workbook()
    book.active.append(COLUMNS)
    for row in rows:
        book.active.append(row)
    data = BytesIO()
    book.save(data)
    return SimpleUploadedFile("i.xlsx", data.getvalue())


class SpreadsheetTests(APITestCase):
    def setUp(self):
        user = User.objects.create_superuser(username="r", email="r@x.mz", password="pw-123456!")
        user.company, user.status = Company.objects.create(name="A"), "active"
        user.save()
        self.client.force_authenticate(user)

    def _import(self, *rows):
        return self.client.post(URL + "import/", {"file": excel(*rows)}, format="multipart")

    def test_import_then_export(self):
        row = ["123", "Mesa", "Mesas", "", 100, 90, 50, 2, ""]
        self.assertEqual(self._import(row).data, {"created": 1, "updated": 0})
        self.assertEqual(self._import(row).data, {"created": 0, "updated": 1})
        sheet = load_workbook(BytesIO(self.client.get(URL + "export/").content)).active
        self.assertEqual(sheet["B2"].value, "Mesa")

    def test_error_saves_nothing(self):
        res = self._import(["1", "Ok", "C", "", 1, None, 0, 1, ""], ["2", "Mau", "C", "", "abc", None, 0, 1, ""])
        self.assertEqual(res.status_code, 400)
        self.assertEqual(Product.objects.count(), 0)
