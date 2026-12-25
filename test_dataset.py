import json
import unittest
from pathlib import Path


DATA = Path(__file__).parent / "data"


class CatalogDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.restaurants = json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
        cls.dishes = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
        cls.intents = json.loads((DATA / "intents.json").read_text(encoding="utf-8"))

    def test_expected_dataset_sizes_and_unique_ids(self):
        self.assertEqual(len(self.restaurants), 120)
        self.assertEqual(len(self.dishes), 3000)
        self.assertEqual(len(self.intents), 40)
        for rows in (self.restaurants, self.dishes, self.intents):
            ids = [row["id"] for row in rows]
            self.assertEqual(len(ids), len(set(ids)))

    def test_dish_records_reference_restaurants_and_have_safety_fields(self):
        restaurant_ids = {row["id"] for row in self.restaurants}
        for dish in self.dishes:
            self.assertIn(dish["restaurant_id"], restaurant_ids)
            self.assertIn(dish["veg_type"], {"veg", "egg", "nonveg"})
            self.assertIsInstance(dish["allergens"], list)
            self.assertIsInstance(dish["jain_friendly"], bool)


if __name__ == "__main__":
    unittest.main()
