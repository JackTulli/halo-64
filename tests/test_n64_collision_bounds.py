"""Synthetic collision graph termination controls, without retail data."""
import struct
import unittest
from tools.n64.collision import CHILD_BIAS,CollisionBSP,NONE,SIGN,child16,compact_rows

class CollisionBoundsTests(unittest.TestCase):
    def bsp(self):
        b=CollisionBSP();b.nodes=[(0,NONE,SIGN)];b.planes=[(0.,0.,1.,0.)]
        b.leaves=[(0,0,0)];b.nodes2d=[(1.,0.,0.,NONE,SIGN)]
        return b

    def test_point_front_back_and_terminal_path(self):
        b=self.bsp()
        self.assertEqual(b.test_point((0,0,1)),0)
        self.assertEqual(b.test_point((0,0,-1)),NONE)
        b.nodes=[(0,NONE,1),(0,NONE,SIGN)]
        self.assertEqual(b.test_point((0,0,1)),0)

    def test_point_cycles_empty_and_invalid_node(self):
        for nodes in ([],[(0,0,0)],[(0,1,1),(0,0,0)],[(0,10,10)]):
            b=self.bsp();b.nodes=nodes
            with self.subTest(nodes=nodes),self.assertRaises(ValueError):b.test_point((0,0,1))

    def test_2d_front_back_and_root_leaf(self):
        b=self.bsp()
        self.assertEqual(b.bsp2d_test_point(0,(1,0)),0)
        self.assertEqual(b.bsp2d_test_point(0,(-1,0)),NONE)
        self.assertEqual(b.bsp2d_test_point(SIGN|3,(0,0)),3)
        self.assertEqual(b.bsp2d_test_point(NONE,(0,0)),NONE)
        b.nodes2d=[(1.,0.,0.,NONE,1),(1.,0.,0.,NONE,SIGN)]
        self.assertEqual(b.bsp2d_test_point(0,(1,0)),0)

    def test_2d_cycles_and_invalid_node(self):
        for nodes in ([],[(1.,0.,0.,0,0)],[(1.,0.,0.,1,1),(1.,0.,0.,0,0)],[(1.,0.,0.,4,4)]):
            b=self.bsp();b.nodes2d=nodes
            with self.subTest(nodes=nodes),self.assertRaises(ValueError):b.bsp2d_test_point(0,(0,0))

    def test_vector_normal_termination_and_repeated_calls(self):
        b=self.bsp()
        for _ in range(3):self.assertIsNone(b.test_vector((0,0,1),(0,0,-2)))
        b.nodes=[(0,1,1),(0,SIGN,SIGN)]
        # Shared child is a valid DAG, not an active-path cycle.
        self.assertIsNone(b.test_vector((0,0,1),(0,0,-2)))

    def test_vector_node_cycles_and_invalid_node(self):
        for nodes in ([],[(0,0,0)],[(0,1,1),(0,0,0)],[(0,10,10)]):
            b=self.bsp();b.nodes=nodes
            with self.subTest(nodes=nodes),self.assertRaises(ValueError):b.test_vector((0,0,1),(0,0,-2))

    def test_vector_rejects_nested_2d_cycle(self):
        b=self.bsp();b.leaves=[(0,1,0)];b.references=[(0,0)];b.nodes2d=[(1.,0.,0.,0,0)]
        with self.assertRaisesRegex(ValueError,'BSP2D'):
            b.test_vector((0,0,1),(0,0,-2))

def child_from16(value):
    """bsp3d.h bsp_child_index_unpack"""
    value+=CHILD_BIAS
    return value if value>=0 or value==NONE else SIGN|(-2-value)

class CompactCollisionTests(unittest.TestCase):
    def test_child_round_trip_at_the_limits(self):
        for value in (0,1,38961,45055,NONE,SIGN,SIGN|1,SIGN|19410,SIGN|20478):
            stored=child16(value)
            with self.subTest(value=value):
                self.assertTrue(-0x8000<=stored<0x8000)
                self.assertEqual(child_from16(stored),value)

    def test_every_child_has_its_own_number(self):
        values=[NONE,*range(45056),*(SIGN|leaf for leaf in range(20479))]
        self.assertEqual(len({child16(value) for value in values}),len(values))
        self.assertEqual(len(values),1<<16)

    def test_child_past_16_bits_is_refused(self):
        for value in (45056,SIGN|20479):
            with self.subTest(value=value),self.assertRaises(ValueError):child16(value)

    def test_rows_and_their_sizes(self):
        count,data=compact_rows('nodes',[(3,NONE,SIGN|7),(4,40000,2)])
        self.assertEqual((count,len(data)),(2,12))
        plane,back,front=struct.unpack('>3h',data[:6])
        self.assertEqual((plane,child_from16(back),child_from16(front)),(3,NONE,SIGN|7))
        count,data=compact_rows('leaves',[(1,2,40000)])
        self.assertEqual(struct.unpack('>BBH',data),(1,2,40000))

    def test_empty_leaf_names_no_reference(self):
        for first in (NONE,0,70000):
            with self.subTest(first=first):
                self.assertEqual(compact_rows('leaves',[(1,0,first)])[1],struct.pack('>BBH',1,0,0))

    def test_leaf_past_the_layout_is_refused(self):
        for row in ((0,256,0),(0,1,NONE),(0,1,0x10000),(256,1,0)):
            with self.subTest(row=row),self.assertRaises(ValueError):compact_rows('leaves',[row])

if __name__=='__main__':unittest.main()
