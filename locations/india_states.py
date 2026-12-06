"""
The 36 states and union territories of India with their GST codes.

code     = short code used on GST documents (e.g. MH)
gst_code = 2-digit GST state code, the first 2 digits of a GSTIN (e.g. 27)

Loaded by `python manage.py seed_catalog` and used by the migration that
turned City.state from text into a State link. Admin can edit them later.
"""

INDIA_STATES = [
    ("Jammu and Kashmir", "JK", "01"),
    ("Himachal Pradesh", "HP", "02"),
    ("Punjab", "PB", "03"),
    ("Chandigarh", "CH", "04"),
    ("Uttarakhand", "UK", "05"),
    ("Haryana", "HR", "06"),
    ("Delhi", "DL", "07"),
    ("Rajasthan", "RJ", "08"),
    ("Uttar Pradesh", "UP", "09"),
    ("Bihar", "BR", "10"),
    ("Sikkim", "SK", "11"),
    ("Arunachal Pradesh", "AR", "12"),
    ("Nagaland", "NL", "13"),
    ("Manipur", "MN", "14"),
    ("Mizoram", "MZ", "15"),
    ("Tripura", "TR", "16"),
    ("Meghalaya", "ML", "17"),
    ("Assam", "AS", "18"),
    ("West Bengal", "WB", "19"),
    ("Jharkhand", "JH", "20"),
    ("Odisha", "OD", "21"),
    ("Chhattisgarh", "CG", "22"),
    ("Madhya Pradesh", "MP", "23"),
    ("Gujarat", "GJ", "24"),
    ("Dadra and Nagar Haveli and Daman and Diu", "DN", "26"),
    ("Maharashtra", "MH", "27"),
    ("Karnataka", "KA", "29"),
    ("Goa", "GA", "30"),
    ("Lakshadweep", "LD", "31"),
    ("Kerala", "KL", "32"),
    ("Tamil Nadu", "TN", "33"),
    ("Puducherry", "PY", "34"),
    ("Andaman and Nicobar Islands", "AN", "35"),
    ("Telangana", "TS", "36"),
    ("Andhra Pradesh", "AD", "37"),
    ("Ladakh", "LA", "38"),
]
