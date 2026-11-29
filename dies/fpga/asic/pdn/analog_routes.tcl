# Pad-to-band routes for the six analog nets (dies/fpga/PLAN.md F13), sourced from pdn_cfg.tcl
# inside OpenROAD.GeneratePDN, so placement and routing see them as fixed metal.
#
# Why they are drawn here: OpenROAD.Padring runs place_io_terminals on asig_5p0/ASIG5V, which
# makes each analog_PAD[i] net SPECIAL. On an asig_5p0 that pin is also the core-side pin, so
# the band pin sits on a special net and the router never wires it (first chip LVS: six band
# pins on their own nets). These nets also want wide metal: VS and FORCE carry DUT current.
#
# Geometry, all M5 except the via stack at each pad:
#   pad stack  ASIG5V's eight M2 fingers end at the pad's inner edge. In the gap between that
#              edge and the core ring (>= 8 um): an M2 bar on the finger ends, then M3, M4, M5
#              rects joined by via arrays.
#   north      FORCE, SENSE: one straight M5 drop from the stack to the band's M5 pin pad.
#   west       VS, VD, VG, AVDD: M5 from the stack across the ring, a riser in the M5-free strip
#              left of lane 0's column spines, a turn in above the spines, and up onto the pin
#              pad. The lowest pad takes the rightmost riser and the lowest turn, so nothing
#              crosses (pin columns in band.py TOP_PIN_X are ordered to match).

# LibreLane sources PDN_CFG inside a proc: make the shared handles real globals
global ana_block ana_tech ana_dbu ana_band
set ana_block [ord::get_db_block]
set ana_tech [ord::get_db_tech]
set ana_dbu [$ana_block getDefUnits]

proc ana_d {um} {
    # microns -> DBU, on the 5 nm grid
    global ana_dbu
    set g [expr {$ana_dbu / 200}]
    return [expr {int(round($um * $ana_dbu / double($g))) * $g}]
}

proc ana_u {dbu} {
    global ana_dbu
    return [expr {$dbu / double($ana_dbu)}]
}

# master -> placed coordinates for an instance (odb orientation names)
proc ana_xform {inst x y} {
    set m [$inst getMaster]
    set W [$m getWidth]
    set H [$m getHeight]
    set b [$inst getBBox]
    switch [$inst getOrient] {
        R0    { set p [list $x $y] }
        R90   { set p [list [expr {$H - $y}] $x] }
        R180  { set p [list [expr {$W - $x}] [expr {$H - $y}]] }
        R270  { set p [list $y [expr {$W - $x}]] }
        MY    { set p [list [expr {$W - $x}] $y] }
        MX    { set p [list $x [expr {$H - $y}]] }
        MXR90 { set p [list $y $x] }
        MYR90 { set p [list [expr {$H - $y}] [expr {$W - $x}]] }
        default { error "ana: orientation [$inst getOrient] of [$inst getName]" }
    }
    return [list [expr {[lindex $p 0] + [$b xMin]}] [expr {[lindex $p 1] + [$b yMin]}]]
}

# bbox (DBU) of an instance pin's shapes on one layer
proc ana_pin_box {inst pin layer} {
    set mt [[$inst getMaster] findMTerm $pin]
    if {$mt == "NULL"} { error "ana: no pin $pin on [$inst getName]" }
    set box {}
    foreach mp [$mt getMPins] {
        foreach g [$mp getGeometry] {
            if {[[$g getTechLayer] getName] != $layer} { continue }
            set a [ana_xform $inst [$g xMin] [$g yMin]]
            set c [ana_xform $inst [$g xMax] [$g yMax]]
            set r [list [expr {min([lindex $a 0], [lindex $c 0])}] [expr {min([lindex $a 1], [lindex $c 1])}] \
                        [expr {max([lindex $a 0], [lindex $c 0])}] [expr {max([lindex $a 1], [lindex $c 1])}]]
            if {$box == {}} {
                set box $r
            } else {
                set box [list [expr {min([lindex $box 0], [lindex $r 0])}] [expr {min([lindex $box 1], [lindex $r 1])}] \
                              [expr {max([lindex $box 2], [lindex $r 2])}] [expr {max([lindex $box 3], [lindex $r 3])}]]
            }
        }
    }
    if {$box == {}} { error "ana: pin $pin of [$inst getName] has no $layer shape" }
    return $box
}

proc ana_rect {sw layer x0 y0 x1 y1} {
    global ana_tech
    odb::dbSBox_create $sw [$ana_tech findLayer $layer] [ana_d $x0] [ana_d $y0] [ana_d $x1] [ana_d $y1] STRIPE
}

# one generated via array filling (x0, y0)-(x1, y1) um, cut 0.26 at the array pitch (V*.2b),
# 0.06 enclosure (V*.3, V*.4); both metals must already cover the rectangle
proc ana_vias {sw cut x0 y0 x1 y1} {
    global ana_block ana_tech
    set lo [dict get {Via2 Metal2 Via3 Metal3 Via4 Metal4} $cut]
    set hi [dict get {Via2 Metal3 Via3 Metal4 Via4 Metal5} $cut]
    set c [ana_d 0.26]; set s [ana_d 0.36]; set e [ana_d 0.06]; set g [ana_d 0.01]
    set w [expr {[ana_d $x1] - [ana_d $x0]}]
    set h [expr {[ana_d $y1] - [ana_d $y0]}]
    set nc [expr {($w - 2 * $e - $c - 2 * $g) / ($c + $s) + 1}]
    set nr [expr {($h - 2 * $e - $c - 2 * $g) / ($c + $s) + 1}]
    if {$nc < 1 || $nr < 1} { error "ana: no room for $cut in $x0 $y0 $x1 $y1" }
    set name "ana_${cut}_${nr}x${nc}"
    set v [$ana_block findVia $name]
    if {$v == "NULL"} {
        set p [odb::dbViaParams]
        $p setBottomLayer [$ana_tech findLayer $lo]
        $p setCutLayer [$ana_tech findLayer $cut]
        $p setTopLayer [$ana_tech findLayer $hi]
        $p setXCutSize $c; $p setYCutSize $c
        $p setXCutSpacing $s; $p setYCutSpacing $s
        $p setXBottomEnclosure $e; $p setYBottomEnclosure $e
        $p setXTopEnclosure $e; $p setYTopEnclosure $e
        $p setNumCutRows $nr; $p setNumCutCols $nc
        set v [odb::dbVia_create $ana_block $name]
        $v setViaParams $p
        $v setViaGenerateRule [$ana_tech findViaGenerateRule ${cut}_GEN_HH]
    }
    # centre on the 5 nm grid: the array's half-extent is a whole number of grid steps
    set cx [expr {([ana_d $x0] + [ana_d $x1]) / 2}]
    set cy [expr {([ana_d $y0] + [ana_d $y1]) / 2}]
    set q [ana_d 0.005]
    set cx [expr {($cx / $q) * $q}]
    set cy [expr {($cy / $q) * $q}]
    odb::dbSBox_create $sw $v $cx $cy STRIPE
    return [expr {$nr * $nc}]
}

# M2 bar on the finger ends + M3/M4/M5 + via arrays, in the pad-to-ring gap.
# (x0 y0 x1 y1): the M3-M5 rect; m2: the M2 bar.
proc ana_stack {sw m2 r} {
    lassign $m2 a0 b0 a1 b1
    lassign $r x0 y0 x1 y1
    ana_rect $sw Metal2 $a0 $b0 $a1 $b1
    foreach l {Metal3 Metal4 Metal5} { ana_rect $sw $l $x0 $y0 $x1 $y1 }
    set n 0
    foreach cut {Via2 Via3 Via4} { incr n [ana_vias $sw $cut $x0 $y0 $x1 $y1] }
    return $n
}

set ana_band [$ana_block findInst i_chip_core.u_band]
if {$ana_band == "NULL"} { error "ana: no i_chip_core.u_band" }
set ana_core [$ana_block getCoreArea]
set ana_cx0 [ana_u [$ana_core xMin]]
set ana_cy1 [ana_u [$ana_core yMax]]
# outer edge of the core ring (pdn_cfg.tcl add_pdn_ring: VDD and VSS rings, core_offset out)
set ana_ring_w [expr {$::env(PDN_CORE_RING_VOFFSET) + 2 * $::env(PDN_CORE_RING_VWIDTH) + $::env(PDN_CORE_RING_VSPACING)}]
set ana_ring_h [expr {$::env(PDN_CORE_RING_HOFFSET) + 2 * $::env(PDN_CORE_RING_HWIDTH) + $::env(PDN_CORE_RING_HSPACING)}]
set ana_ring_x0 [expr {$ana_cx0 - $ana_ring_w}]
set ana_ring_y1 [expr {$ana_cy1 + $ana_ring_h}]

set ANA_DEPTH 7.5     ;# stack depth from the pad edge (M2 bar)
set ANA_INSET 1.0     ;# M3-M5 start this far from the pad edge (pad M3 OBS ends 1.61 inside)
set ANA_GAP_MIN 8.0   ;# pad edge to ring: stack depth + 0.5 um
set ANA_W_WEST 20.0   ;# west pad run and riser width (MSLOT: <= 30 um unslotted)
set ANA_W_TURN 12.0   ;# west turn width
set ANA_TURN_PITCH 15.0
set ANA_RISER_PITCH 25.0
set ANA_RISER_X0 4.0  ;# first riser this far right of the core edge
set ANA_TURN_CLEAR 5.0 ;# top turn this far below the lowest band pin

# net, band pin, side; west nets in riser order, left to right
set ana_north {{analog_PAD[0] FORCE} {analog_PAD[1] SENSE}}
set ana_west {{analog_PAD[5] VS} {analog_PAD[4] VD} {analog_PAD[3] VG} {analog_PAD[2] AVDD}}

proc ana_net {name} {
    global ana_block
    set n [$ana_block findNet $name]
    if {$n == "NULL"} { error "ana: no net $name" }
    # the pad's ASIG5V iterm names the pad instance
    set pad ""
    foreach it [$n getITerms] {
        if {[[$it getMTerm] getName] == "ASIG5V"} { set pad [$it getInst] }
    }
    if {$pad == ""} { error "ana: $name reaches no asig_5p0" }
    if {![$n isSpecial]} { $n setSpecial }
    return [list $n $pad [odb::dbSWire_create $n ROUTED]]
}

set ana_pins {}
foreach e [concat $ana_north $ana_west] {
    lassign $e net pin
    set pb [ana_pin_box $ana_band $pin Metal5]
    dict set ana_pins $pin [list [ana_u [lindex $pb 0]] [ana_u [lindex $pb 1]] [ana_u [lindex $pb 2]] [ana_u [lindex $pb 3]]]
}
set ana_pin_ymin 1e9
dict for {p b} $ana_pins { set ana_pin_ymin [expr {min($ana_pin_ymin, [lindex $b 1])}] }

# ---- north: FORCE, SENSE
foreach e $ana_north {
    lassign $e net pin
    lassign [ana_net $net] n pad sw
    lassign [ana_pin_box $pad ASIG5V Metal2] f0 f1 f2 f3
    set fx0 [ana_u $f0]; set fx1 [ana_u $f2]; set edge [ana_u $f1]
    if {$edge - $ana_ring_y1 < $ANA_GAP_MIN} { error "ana: $net pad edge $edge is [expr {$edge - $ana_ring_y1}] um from the ring" }
    lassign [dict get $ana_pins $pin] px0 py0 px1 py1
    if {$px0 < $fx0 || $px1 > $fx1} { error "ana: $pin pin x $px0-$px1 is not under the $net fingers $fx0-$fx1" }
    set top [expr {$edge - $ANA_INSET}]
    set nv [ana_stack $sw [list $fx0 [expr {$edge - $ANA_DEPTH}] $fx1 $edge] \
                         [list $fx0 [expr {$edge - $ANA_DEPTH}] $fx1 $top]]
    ana_rect $sw Metal5 $px0 $py0 $px1 $top
    puts "\[INFO\] analog route $net -> u_band/$pin: M5 drop x $px0-$px1, y $py0-$top; $nv cuts"
}

# ---- west: VS VD VG AVDD (riser order left to right; the pads go down the edge in reverse)
set k 0
set nw [llength $ana_west]
foreach e $ana_west {
    lassign $e net pin
    lassign [ana_net $net] n pad sw
    lassign [ana_pin_box $pad ASIG5V Metal2] f0 f1 f2 f3
    set fy0 [ana_u $f1]; set fy1 [ana_u $f3]; set edge [ana_u $f2]
    if {$ana_ring_x0 - $edge < $ANA_GAP_MIN} { error "ana: $net pad edge $edge is [expr {$ana_ring_x0 - $edge}] um from the ring" }
    lassign [dict get $ana_pins $pin] px0 py0 px1 py1
    set yc [expr {($fy0 + $fy1) / 2.0}]
    set rx0 [expr {$ana_cx0 + $ANA_RISER_X0 + $k * $ANA_RISER_PITCH}]
    set rx1 [expr {$rx0 + $ANA_W_WEST}]
    if {$rx1 > $px0} { error "ana: $net riser $rx0-$rx1 is not left of its pin $px0" }
    # rightmost riser (last, lowest pad) turns lowest: its turn runs under the others' pins
    set ty1 [expr {$ana_pin_ymin - $ANA_TURN_CLEAR - $k * $ANA_TURN_PITCH}]
    set ty0 [expr {$ty1 - $ANA_W_TURN}]
    set x0 [expr {$edge + $ANA_INSET}]
    set nv [ana_stack $sw [list $edge $fy0 [expr {$edge + $ANA_DEPTH}] $fy1] \
                         [list $x0 $fy0 [expr {$edge + $ANA_DEPTH}] $fy1]]
    set h 0.5
    ana_rect $sw Metal5 $x0 [expr {$yc - $ANA_W_WEST * $h}] $rx1 [expr {$yc + $ANA_W_WEST * $h}]
    ana_rect $sw Metal5 $rx0 [expr {$yc - $ANA_W_WEST * $h}] $rx1 $ty1
    ana_rect $sw Metal5 $rx0 $ty0 $px1 $ty1
    ana_rect $sw Metal5 $px0 $ty0 $px1 $py1
    puts "\[INFO\] analog route $net -> u_band/$pin: y $yc, riser x $rx0-$rx1, turn y $ty0-$ty1, pin x $px0-$px1; $nv cuts"
    incr k
}

# ---- band power joins (F11). The core M4 straps share the band's lane pitch and phase, but
# pdngen never joins a strap to a macro pin on the same layer: it stops each strap 0.56 um
# short of the band (PDN_SKIPTRIM; 14.6/16.7 um with trimming), drops a macro-grid strap laid
# on the stripes as floating (PDN-0200), and cuts around pre-drawn same-net stubs (PDN-0179).
# So once pdngen returns, every M4 strap that ends at the band's edge on a VDD/VSS stripe is
# extended 1 um into that stripe. A Tcl trace, not a rename (a renamed pdngen hangs); pdn.tcl
# runs check_power_grid after pdngen, so the PSM check sees the joins.
proc ana_band_joins {args} {
    global ana_block ana_band
    set bb [$ana_band getBBox]
    set by0 [$bb yMin]; set by1 [$bb yMax]
    set reach [ana_d 25.0]
    set into [ana_d 1.0]
    set nj 0
    foreach pnet {VDD VSS} {
        set n [$ana_block findNet $pnet]
        set stripes {}
        foreach mp [[[$ana_band getMaster] findMTerm $pnet] getMPins] {
            foreach g [$mp getGeometry] {
                if {[[$g getTechLayer] getName] != "Metal4"} { continue }
                lappend stripes [list [lindex [ana_xform $ana_band [$g xMin] 0] 0] [lindex [ana_xform $ana_band [$g xMax] 0] 0]]
            }
        }
        set adds {}
        foreach sw [$n getSWires] {
            foreach b [$sw getWires] {
                if {[$b isVia] || [[$b getTechLayer] getName] != "Metal4"} { continue }
                if {[$b getDY] <= [$b getDX]} { continue }
                foreach s $stripes {
                    lassign $s sx0 sx1
                    if {[$b xMin] < $sx0 || [$b xMax] > $sx1} { continue }
                    if {[$b yMax] <= $by0 && $by0 - [$b yMax] <= $reach} {
                        lappend adds [list [$b xMin] [$b yMax] [$b xMax] [expr {$by0 + $into}]]
                    } elseif {[$b yMin] >= $by1 && [$b yMin] - $by1 <= $reach} {
                        lappend adds [list [$b xMin] [expr {$by1 - $into}] [$b xMax] [$b yMin]]
                    }
                }
            }
        }
        set sw [odb::dbSWire_create $n ROUTED]
        foreach a $adds {
            lassign $a x0 y0 x1 y1
            odb::dbSBox_create $sw [[ord::get_db_tech] findLayer Metal4] $x0 $y0 $x1 $y1 STRIPE
            incr nj
        }
    }
    puts "\[INFO\] band power joins: $nj M4 strap ends extended into the band's VDD/VSS stripes"
    if {$nj < 4 * [llength [[[$ana_band getMaster] findMTerm VDD] getMPins]]} {
        puts "\[WARNING\] band power joins: expected 2 per stripe per net"
    }
}
trace add execution pdngen leave ana_band_joins
