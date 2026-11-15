import unittest

from api import RecommendationRequest, recommendation_for


class ApiProvenanceTests(unittest.TestCase):
    def test_response_discloses_source_types_and_unverified_soil_metadata(self):
        response = recommendation_for(RecommendationRequest(planting_month="November"))

        provenance = {source["dataset"]: source for source in response["data_provenance"]}
        self.assertIn("OpenStreetMap contributors", provenance["location"]["source_name"])
        self.assertIn("NASA POWER", provenance["climate"]["source_name"])
        self.assertIn("not farm weather-station", provenance["climate"]["data_type"])
        self.assertIn("not independently verified", provenance["soil"]["source_name"])
        self.assertIn("unverified", response["soil_texture_source"])
        self.assertTrue(any(
            "source/version/licence verification is incomplete" in warning.casefold()
            for warning in response["warnings"]
        ))


if __name__ == "__main__":
    unittest.main()
