# Uses only the extraction directory owned by this bootloader.
wm title . "SAV Imports | Loading"
font create savStage -family "Segoe UI" -size -20 -weight bold
font create savDetail -family "Segoe UI" -size -14
.root.canvas create text 52 398 -anchor nw -font savStage -fill "#eee6f7" -text "Unpacking bundled resources..." -tags savStage
.root.canvas create rectangle 52 464 52 478 -outline {} -fill "#a855dc" -tags savBar
.root.canvas create text 53 432 -anchor nw -font savDetail -fill "#a99db5" -text "Preparing extraction..." -tags savDetail
set sav_started [clock milliseconds]
set sav_last_time $sav_started
set sav_last_bytes 0
set sav_rate 0.0
set sav_phase ""
proc sav_phase_changed {args} {
    global status_text sav_phase
    if {[string match "SAV:*" $status_text]} {
        set sav_phase [string range $status_text 4 end]
    }
}
trace add variable status_text write sav_phase_changed
proc sav_tick {} {
    global env sav_sizes sav_total sav_started sav_last_time sav_last_bytes sav_rate sav_phase
    set c .root.canvas
    if {![winfo exists $c]} {return}
    if {$sav_phase ne ""} {
        $c itemconfigure savStage -text $sav_phase
        $c coords savBar 52 464 972 478
        $c itemconfigure savDetail -text "Resources unpacked  |  Starting the workspace"
    } elseif {[info exists env(_PYI_APPLICATION_HOME_DIR)]} {
        set root $env(_PYI_APPLICATION_HOME_DIR)
        set done 0
        foreach {name size} $sav_sizes {
            if {![catch {file size [file join $root $name]} n]} {
                incr done [expr {min($n,$size)}]
            }
        }
        set now [clock milliseconds]
        set dt [expr {max(1,$now-$sav_last_time)/1000.0}]
        set speed [expr {max(0,$done-$sav_last_bytes)/$dt}]
        if {$sav_rate<=0} {set sav_rate $speed} else {set sav_rate [expr {0.8*$sav_rate+0.2*$speed}]}
        set sav_last_time $now
        set sav_last_bytes $done
        set fraction [expr {min(1.0,double($done)/$sav_total)}]
        $c coords savBar 52 464 [expr {52+920*$fraction}] 478
        set detail [format "%.2f / %.2f GiB   |   %d%%" [expr {$done/1073741824.0}] [expr {$sav_total/1073741824.0}] [expr {int(100*$fraction)}]]
        if {$fraction>=1} {
            $c itemconfigure savStage -text "Finishing extraction..."
            append detail "   |   Preparing app"
        } elseif {$sav_rate>1048576 && $now-$sav_started>2500 && $speed>0} {
            set eta [expr {max(1,int(ceil(($sav_total-$done)/$sav_rate)))}]
            append detail [format "   |   ~%d s remaining" $eta]
        }
        $c itemconfigure savDetail -text $detail
    } else {
        $c itemconfigure savDetail -text "Unpacking resources  |  Please wait"
    }
    after 350 sav_tick
}
after 50 sav_tick
