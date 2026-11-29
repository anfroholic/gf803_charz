current_design $::env(DESIGN_NAME)
set_units -time ns

set clock_port __VIRTUAL_CLK__
if { [info exists ::env(CLOCK_PORT)] } {
    set port_count [llength $::env(CLOCK_PORT)]

    if { $port_count == "0" } {
        puts "\[WARNING] No CLOCK_PORT found. A dummy clock will be used."
    } elseif { $port_count != "1" } {
        puts "\[WARNING] Multi-clock files are not currently supported by the base SDC file. Only the first clock will be constrained."
    }

    if { $port_count > "0" } {
        set ::clock_port [lindex $::env(CLOCK_PORT) 0]
    }
}

if { $::env(CLOCK_PORT) == $::env(CLOCK_NET) } {
    set port_args [get_ports $clock_port]
} else {
    # This should actually use CLOCK_PIN?
    set port_args [get_pins [lindex $::env(CLOCK_NET) 0]]
}

puts "\[INFO] Using clock $clock_port…"
create_clock {*}$port_args -name $clock_port -period $::env(CLOCK_PERIOD)

set input_delay_value [expr $::env(CLOCK_PERIOD) * $::env(IO_DELAY_CONSTRAINT) / 100]
set output_delay_value [expr $::env(CLOCK_PERIOD) * $::env(IO_DELAY_CONSTRAINT) / 100]
puts "\[INFO] Setting output delay to: $output_delay_value"
puts "\[INFO] Setting input delay to: $input_delay_value"

set_max_fanout $::env(MAX_FANOUT_CONSTRAINT) [current_design]
if { [info exists ::env(MAX_TRANSITION_CONSTRAINT)] } {
    set_max_transition $::env(MAX_TRANSITION_CONSTRAINT) [current_design]
}
if { [info exists ::env(MAX_CAPACITANCE_CONSTRAINT)] } {
    set_max_capacitance $::env(MAX_CAPACITANCE_CONSTRAINT) [current_design]
}

set clocks [get_clocks $clock_port]

# Bidirectional pads
set clk_core_inout_ports [get_ports { 
    bidir_PAD[*]
}] 

set_input_delay -min 0 -clock $clocks $clk_core_inout_ports
set_input_delay -max $input_delay_value -clock $clocks $clk_core_inout_ports
set_output_delay $output_delay_value -clock $clocks $clk_core_inout_ports

# Input-only pads
set clk_core_input_ports [get_ports { 
    rst_n_PAD
    input_PAD[*]
}] 

set_input_delay -min 0 -clock $clocks $clk_core_input_ports
set_input_delay -max $input_delay_value -clock $clocks $clk_core_input_ports

# Output load
set cap_load [expr $::env(OUTPUT_CAP_LOAD) / 1000.0]
puts "\[INFO] Setting load to: $cap_load"
set_load $cap_load [all_outputs]

puts "\[INFO] Setting clock uncertainty to: $::env(CLOCK_UNCERTAINTY_CONSTRAINT)"
set_clock_uncertainty $::env(CLOCK_UNCERTAINTY_CONSTRAINT) $clocks

puts "\[INFO] Setting clock transition to: $::env(CLOCK_TRANSITION_CONSTRAINT)"
set_clock_transition $::env(CLOCK_TRANSITION_CONSTRAINT) $clocks

puts "\[INFO] Setting timing derate to: $::env(TIME_DERATING_CONSTRAINT)%"
set_timing_derate -early [expr 1-[expr $::env(TIME_DERATING_CONSTRAINT) / 100]]
set_timing_derate -late [expr 1+[expr $::env(TIME_DERATING_CONSTRAINT) / 100]]

if { [info exists ::env(OPENLANE_SDC_IDEAL_CLOCKS)] && $::env(OPENLANE_SDC_IDEAL_CLOCKS) } {
    unset_propagated_clock [all_clocks]
} else {
    set_propagated_clock [all_clocks]
}


# ---------------------------------------------------------------- FPGA die additions
# Ring oscillators: free-running loops of hand-placed cells (names contain ro_stg). Their
# paths are not synchronous to clk; the counters downstream are asynchronous dividers.
set_false_path -through [get_pins -hierarchical *ro_stg*]
# dut_band is analog: CMP outputs are asynchronous (trip flops are cleared by them) and its
# inputs are static configuration from registers.
set_false_path -from [get_pins -hierarchical u_band/CMP*]
set_false_path -to [get_pins -hierarchical u_band/*]
# Lane pins (bidir 2-13, 16-23, 28-39), the RO/CMP debug pins (24, 25) and the soft
# loopback outputs (15, 27) carry DUT trips, RO divisions and clk/2^p that the tester counts
# or captures asynchronously (dies/fpga/rtl/REGMAP.md section 1). Only MISO (0) and ALERT (1)
# are timed against clk.
set fc_async_out {}
for {set k 2} {$k < 40} {incr k} {
    if {$k != 14 && $k != 26} { lappend fc_async_out "bidir_PAD\[$k\]" }
}
set_false_path -to [get_ports $fc_async_out]
# Every pad input reaches the core only through a 2-flop synchronizer (chip_core: input_in ->
# u_in_sync, bidir_in -> u_bidir_sync; SPI is oversampled on clk), apart from the two
# soft-loopback bits, which go combinationally to pads already false-pathed above. The tester
# drives them asynchronously, so a pad -> s1 hold check measures nothing; run 2026-11-26_17-34-56
# failed hold at -0.96 ns (tt) on bidir_PAD[19] -> u_bidir_sync.s1[19] after routing (PLAN.md F17).
set_false_path -from [get_ports {input_PAD[*] bidir_PAD[*]}]
