"""GF180MCU (gf180mcuD, open_pdks 792ef670) layers and design rules used by the generators.

Every rule value here was read from the foundry KLayout deck
(`libs.tech/klayout/tech/drc/rule_decks/*.rb`) and carries its rule ID, so it can be
checked against the deck. The deck is the authority: when the two disagree, fix this file.

All values are in microns. LV = 3.3 V devices, MV = 5/6 V devices (inside DUALGATE).
"""
from dataclasses import dataclass

GRID = 0.005  # manufacturing grid; *_OFFGRID rules flag anything off it

# (layer, datatype). From lvs/rule_decks/layers_definitions.lvs and gf180mcu.map.
L = {
    "COMP": (22, 0),
    "DNWELL": (12, 0),
    "NWELL": (21, 0),
    "LVPWELL": (204, 0),
    "DUALGATE": (55, 0),
    "POLY2": (30, 0),
    "NPLUS": (32, 0),
    "PPLUS": (31, 0),
    "SAB": (49, 0),
    "NAT": (5, 0),
    "V5_XTOR": (112, 1),
    "CONTACT": (33, 0),
    "METAL1": (34, 0),
    "VIA1": (35, 0),
    "METAL2": (36, 0),
    "VIA2": (38, 0),
    "METAL3": (42, 0),
    "VIA3": (40, 0),
    "METAL4": (46, 0),
    "VIA4": (41, 0),
    "METAL5": (81, 0),
    "PAD": (37, 0),
    "PR_BNDRY": (0, 0),
    # pin labels (text) per metal
    "METAL1_LABEL": (34, 10),
    "METAL2_LABEL": (36, 10),
    "METAL3_LABEL": (42, 10),
    "METAL4_LABEL": (46, 10),
    "METAL5_LABEL": (81, 10),
}

METALS = ["METAL1", "METAL2", "METAL3", "METAL4", "METAL5"]
VIAS = ["VIA1", "VIA2", "VIA3", "VIA4"]  # VIAS[i] joins METALS[i] and METALS[i+1]


@dataclass(frozen=True)
class FeolRules:
    """Front-end rules that differ between 3.3 V (LV) and 6 V (MV) devices."""
    comp_w: float        # DF.1a  min COMP width
    chan_w: float        # DF.2a  min channel width
    comp_s: float        # DF.3a  min COMP space
    sd_ext: float        # DF.6   COMP extension beyond gate
    poly_w: float        # PL.1   poly interconnect width
    poly_comp_s: float   # PL.5a/b field poly to COMP
    nw_encl_pcomp: float  # DF.4c  NWELL overlap of PCOMP
    nw_encl_ncomp: float  # DF.4d  NWELL overlap of NCOMP (well tap)
    nw_s_ncomp: float    # DF.16  NWELL space to NCOMP outside it
    nw_s_pcomp: float    # DF.17  NWELL space to PCOMP outside it
    tap_dist: float      # DF.13/14 max distance from a device COMP to its well/sub tap


LV = FeolRules(comp_w=0.22, chan_w=0.22, comp_s=0.28, sd_ext=0.24, poly_w=0.18,
               poly_comp_s=0.10, nw_encl_pcomp=0.43, nw_encl_ncomp=0.12,
               nw_s_ncomp=0.43, nw_s_pcomp=0.12, tap_dist=20.0)
MV = FeolRules(comp_w=0.30, chan_w=0.30, comp_s=0.36, sd_ext=0.40, poly_w=0.20,
               poly_comp_s=0.30, nw_encl_pcomp=0.60, nw_encl_ncomp=0.16,
               nw_s_ncomp=0.60, nw_s_pcomp=0.16, tap_dist=15.0)

# Minimum drawn gate length per device (PL.2 / NAT.5), microns.
LMIN = {
    "nfet_03v3": 0.28, "pfet_03v3": 0.28,
    "nfet_06v0": 0.70, "pfet_06v0": 0.55,
    "nfet_06v0_nvt": 1.80,
}

# Layer-independent rules
COMP_AREA = 0.2025      # DF.9   min COMP area (um^2)
POLY_ENDCAP = 0.22      # PL.4   poly extension beyond COMP
POLY_S = 0.24           # PL.3a  poly space
CONT = 0.22             # CO.1   contact size (exact)
CONT_S = 0.25           # CO.2a  contact space
CONT_S_ARRAY = 0.28     # CO.2b  contact space in arrays >= 4x4
CONT_ENC_POLY = 0.07    # CO.3   poly enclosure of contact
CONT_ENC_COMP = 0.07    # CO.4   COMP enclosure of contact
CONT_GATE_S = 0.15      # CO.7   COMP contact to poly space
PCONT_COMP_S = 0.17     # CO.8   poly contact to COMP space
M1_ENC_CONT = 0.06      # CO.6a/b metal1 enclosure of contact (0.06 all round is always legal)
IMP_ENC_COMP = 0.16     # NP.5b / PP.5b implant extension beyond COMP
IMP_ENC_GATE = 0.23     # NP.5a / PP.5a implant overlap of gate
IMP_W = 0.40            # NP.1 / PP.1
IMP_S = 0.40            # NP.2 / PP.2
NW_W = 0.86             # NW.1a
NW_S_DIFF = 1.40        # NW.2b  NWELL space, different potential (LV; MV is 1.70)
DG_ENC_COMP = 0.24      # DV.6
DG_ENC_POLY = 0.40      # DV.8
DG_S_COMP = 0.24        # DV.3
DG_W = 0.70             # DV.5
NAT_ENC_COMP = 2.00     # NAT.1
NAT_S_COMP = 0.30       # NAT.2
NAT_S_NW = 0.50         # NAT.3

# metal width / space / min area (metal.rb METAL_MAP_METAL, M*.3; MT.* for metal5 = metaltop)
METAL_W = {"METAL1": 0.23, "METAL2": 0.28, "METAL3": 0.28, "METAL4": 0.28, "METAL5": 0.44}
METAL_S = {"METAL1": 0.23, "METAL2": 0.28, "METAL3": 0.28, "METAL4": 0.28, "METAL5": 0.46}
METAL_AREA = {"METAL1": 0.1444, "METAL2": 0.1444, "METAL3": 0.1444, "METAL4": 0.1444,
              "METAL5": 0.5625}
VIA = 0.26              # V*.1 via size (exact)
VIA_S = 0.26            # V*.2a
VIA_S_ARRAY = 0.36      # V*.2b
VIA_ENC = 0.06          # V*.3   metal enclosure of via; 0.06 all round is always legal
