"""Reading a Katharà lab folder into a read-only editor document (skf.web.kathara)."""

from __future__ import annotations

import unittest

from skf.web import kathara


def node(document: dict, name: str) -> dict:
    return next(item for item in document["nodes"] if item["name"] == name)


def network_names(document: dict) -> list[str]:
    return [item["name"] for item in document["networks"]]


def kind_of(document: dict, name: str) -> str:
    return next(item["kind"] for item in document["networks"] if item["name"] == name)


class KatharaViewTest(unittest.TestCase):
    def test_skaf_generated_lab(self):
        files = {
            "lab.conf": (
                'sw1[0]="sw1_eth0"\nsw1[1]="sw1_eth1"\nsw1[image]="kathara/base"\n\n'
                'pc1[0]="sw1_eth0"\npc1[image]="kathara/base"\n\n'
                'pc2[0]="sw1_eth1"\npc2[image]="kathara/base"\n\n'
                'r1[0]="lan_a"\nr1[image]="kathara/frr"\n'
                'pc3[0]="lan_a"\npc4[0]="lan_a"\n'
            ),
            "sw1.startup": "ip link add br0 type bridge stp_state 1\nip link set eth0 master br0\n",
            "pc1.startup": "ip address add 10.0.1.11/24 dev eth0\n",
            "pc2.startup": "ip address add 10.0.1.12/24 dev eth0\n",
            "r1.startup": "ip address add 10.10.1.1/24 dev eth0\n\nsystemctl start frr\n",
        }
        document, notes = kathara.view_folder("Oke", files, ["lab.conf", "sw1.startup", "shared/readme"])

        self.assertEqual(notes, [])
        sw1 = node(document, "sw1")
        self.assertEqual(sw1["type"], "switch")
        self.assertEqual([port.get("connect") for port in sw1["ports"]], ["n:pc1", "n:pc2"])
        self.assertNotIn("ip", sw1["ports"][0])
        pc1 = node(document, "pc1")
        self.assertEqual(pc1["type"], "host")
        self.assertEqual(pc1["ports"][0]["switch"], "n:sw1")
        self.assertEqual(pc1["ports"][0]["ip"], "10.0.1.11/24")
        self.assertIsNone(pc1["ports"][0]["network"])
        self.assertEqual(pc1["image"], "kathara/base")
        self.assertNotIn("sw1_eth0", network_names(document))
        self.assertEqual(node(document, "r1")["type"], "router")
        self.assertEqual(kind_of(document, "lan_a"), "lan")
        self.assertEqual(node(document, "r1")["ports"][0]["network"], "l:lan_a")
        self.assertEqual(document["lab"], {"name": "Oke"})
        self.assertEqual(document["version"], 1)
        for item in document["nodes"]:
            self.assertIn(item["id"], document["layout"]["nodes"])
        for item in document["networks"]:
            if item["kind"] == "lan":
                self.assertIn(item["id"], document["layout"]["networks"])

    def test_handwritten_lab(self):
        lab_conf = (
            "# a course lab\r\n"
            "r1[0]=A\r\n"
            'r1[1]="B/02:42:ac:11:00:02"\r\n'
            "pc1[0]='A'\r\n"
            'pc2[2]="B"\r\n'
            'r1[0]="A"\r\n'
            "garbage here\r\n"
            'LAB_DESCRIPTION="demo"\r\n'
            'pc1[bridged]="true"\r\n'
        )
        files = {
            "lab.conf": lab_conf,
            "r1.startup": "ip addr add 10.0.0.1/24 brd + dev eth0\r\nip -4 a add dev eth1 10.0.1.1/24\r\n",
            "pc1.startup": "ifconfig eth0 10.0.0.2 netmask 255.255.255.0 up\r\n",
            "pc2.startup": "ifconfig eth2 10.0.1.2/24 up\n",
        }
        document, notes = kathara.view_folder("demo_folder", files, ["r1/etc/quagga/zebra.conf"])

        r1 = node(document, "r1")
        self.assertEqual(r1["type"], "router")
        self.assertEqual([port["ip"] for port in r1["ports"]], ["10.0.0.1/24", "10.0.1.1/24"])
        self.assertEqual(r1["ports"][1]["network"], "l:B")
        self.assertEqual(node(document, "pc1")["ports"][0]["ip"], "10.0.0.2/24")
        pc2 = node(document, "pc2")
        self.assertEqual(len(pc2["ports"]), 3)
        self.assertIsNone(pc2["ports"][0]["network"])
        self.assertIsNone(pc2["ports"][1]["network"])
        self.assertEqual(pc2["ports"][2]["network"], "l:B")
        self.assertEqual(pc2["ports"][2]["ip"], "10.0.1.2/24")
        self.assertEqual(kind_of(document, "A"), "link")
        self.assertEqual(kind_of(document, "B"), "link")
        self.assertEqual(document["lab"], {"name": "demo_folder", "description": "demo"})
        self.assertIn("lab.conf line 7: not understood: garbage here", notes)
        self.assertIn("lab.conf line 6: r1[0] repeated, the last one is shown", notes)
        self.assertEqual(len(notes), 2)

    def test_router_found_from_startup_or_forwarding(self):
        files = {
            "lab.conf": "a[0]=X\nb[0]=X\nc[0]=X\n",
            "a.startup": "/etc/init.d/zebra start\n",
            "b.startup": "sysctl -w net.ipv4.ip_forward=1\n",
            "c.startup": "ip route add default via 10.0.0.1\n",
        }
        document, _ = kathara.view_folder("lab", files, [])
        self.assertEqual([node(document, n)["type"] for n in "abc"], ["router", "router", "host"])

    def test_router_found_from_lab_conf_sysctl(self):
        files = {"lab.conf": 'r1[0]="lan1"\nr1[sysctl]="net.ipv4.ip_forward=1"\npc1[0]="lan1"\n'}
        document, notes = kathara.view_folder("lab", files, [])
        self.assertEqual(node(document, "r1")["type"], "router")
        self.assertEqual(node(document, "pc1")["type"], "host")
        self.assertEqual(notes, [])

    def test_shared_startup_is_not_a_node(self):
        files = {"lab.conf": "a[0]=X\nb[0]=X\n", "shared.startup": "echo common to every device\n"}
        document, _ = kathara.view_folder("lab", files, [])
        self.assertEqual([item["name"] for item in document["nodes"]], ["a", "b"])

    def test_forwarding_through_proc_makes_a_router(self):
        files = {"lab.conf": "r[0]=X\nh[0]=X\n", "r.startup": "echo 1 > /proc/sys/net/ipv4/ip_forward\n"}
        document, _ = kathara.view_folder("lab", files, [])
        self.assertEqual(node(document, "r")["type"], "router")
        self.assertEqual(node(document, "h")["type"], "host")

    def test_commented_lines_do_not_set_the_type(self):
        files = {
            "lab.conf": "a[0]=X\nb[0]=X\n",
            "a.startup": "# systemctl start frr\nip address add 10.0.0.1/24 dev eth0\n",
            "b.startup": "  #brctl addbr br0\n",
        }
        document, _ = kathara.view_folder("lab", files, [])
        self.assertEqual([node(document, n)["type"] for n in "ab"], ["host", "host"])

    def test_absurd_interface_number_is_skipped(self):
        files = {"lab.conf": "a[0]=X\na[3000000]=Y\nb[0]=X\n"}
        document, notes = kathara.view_folder("lab", files, [])
        self.assertEqual(len(node(document, "a")["ports"]), 1)
        self.assertNotIn("Y", network_names(document))
        self.assertEqual(notes, ["lab.conf line 2: interface number 3000000 is too large, line skipped"])

    def test_switch_on_shared_domain(self):
        files = {
            "lab.conf": "sw1[0]=X\na[0]=X\nb[0]=X\nsw1[1]=lonely\n",
            "sw1.startup": "brctl addbr br0\n",
        }
        document, _ = kathara.view_folder("lab", files, [])
        sw1 = node(document, "sw1")
        self.assertEqual(sw1["type"], "switch")
        self.assertEqual(kind_of(document, "X"), "lan")
        self.assertEqual(sw1["ports"][0]["network"], "l:X")
        self.assertIsNone(sw1["ports"][1]["connect"])
        self.assertNotIn("lonely", network_names(document))

    def test_two_switches_cabled_together(self):
        files = {
            "lab.conf": "sw1[0]=trunk\nsw2[0]=trunk\n",
            "sw1.startup": "ip link add br0 type bridge\n",
            "sw2.startup": "ovs-vsctl add-br br0\n",
        }
        document, _ = kathara.view_folder("lab", files, [])
        self.assertEqual(node(document, "sw1")["ports"][0]["connect"], "n:sw2")
        self.assertEqual(node(document, "sw2")["ports"][0]["connect"], "n:sw1")
        self.assertEqual(document["networks"], [])

    def test_node_with_only_a_startup_file(self):
        files = {"lab.conf": "a[0]=X\n", "b.startup": "echo hi\n"}
        document, _ = kathara.view_folder("lab", files, [])
        self.assertEqual([item["name"] for item in document["nodes"]], ["a", "b"])
        self.assertEqual(node(document, "b")["ports"], [])

    def test_only_first_address_per_interface(self):
        files = {
            "lab.conf": "a[0]=X\nb[0]=X\n",
            "a.startup": "ip address add 10.0.0.1/24 dev eth0\nip address add 10.0.0.9/24 dev eth0\n",
        }
        document, _ = kathara.view_folder("lab", files, [])
        self.assertEqual(node(document, "a")["ports"][0]["ip"], "10.0.0.1/24")
        self.assertIsNone(node(document, "b")["ports"][0]["ip"])

    def test_rejects_bad_input(self):
        for files in (
            {"a.startup": ""},
            {"lab.conf": "", "../x.startup": ""},
            {"lab.conf": "", "notes.txt": ""},
            {"lab.conf": "", "a/b.startup": ""},
            {"lab.conf": "", "a\\b.startup": ""},
        ):
            with self.subTest(files=list(files)):
                with self.assertRaises(kathara.FolderError):
                    kathara.view_folder("lab", files, [])

    def test_empty_lab_conf(self):
        document, notes = kathara.view_folder("lab", {"lab.conf": "\n# nothing\n"}, [])
        self.assertEqual(document["nodes"], [])
        self.assertEqual(document["networks"], [])
        self.assertEqual(notes, ["lab.conf lists no nodes"])


if __name__ == "__main__":
    unittest.main()
