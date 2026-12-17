"""Preflight rejects proven shortages without pretending to solve all packing."""
import unittest

import cv2
import numpy as np

from current_fixture import CurrentRunFixture
import joint_workflow as j
import stock_budget as stock


class StockBudgetTests(CurrentRunFixture, unittest.TestCase):
    def save_brief(self):
        j.write(self.root/'subject-brief.json', self.brief)


    def test_finite_angle_search_is_not_a_proof_for_other_angles(self):
        valid=np.zeros((180,180),np.uint8)
        cv2.fillConvexPoly(valid,cv2.boxPoints(((90,90),(115,15),22)).astype(np.int32),1)
        largest=dict(size_px=[100,8],shape='rectangle')
        result=stock._single_piece(valid,largest,0,1)
        self.assertFalse(result['found'])
        self.assertGreater(result['found_size_px'][0],0)
        self.assertEqual(result['searched_angles'],[0,45,90,135])


if __name__=='__main__':unittest.main()
