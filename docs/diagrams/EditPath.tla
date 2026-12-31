---------------------- MODULE EditPath ----------------------
VARIABLES stage, currentVersion, checked
vars == <<stage, currentVersion, checked>>
Init == /\ stage = "start" /\ currentVersion \in BOOLEAN /\ checked = FALSE
Gate == /\ stage = "start"
        /\ stage' = IF currentVersion THEN "yes" ELSE "no"
        /\ UNCHANGED <<currentVersion, checked>>
Work == /\ stage = "yes" /\ stage' = "work"
        /\ UNCHANGED <<currentVersion, checked>>
Check == /\ stage = "work" /\ stage' = "check"
         /\ checked' \in BOOLEAN /\ UNCHANGED currentVersion
Finish == /\ stage = "check"
          /\ stage' = IF checked THEN "done" ELSE "failed"
          /\ UNCHANGED <<currentVersion, checked>>
Stop == /\ stage \in {"done", "no", "failed"} /\ UNCHANGED vars
ConcurrentSave == /\ stage = "work" /\ stage' = "no"
        /\ checked' = FALSE /\ UNCHANGED currentVersion
Next == ConcurrentSave \/ Gate \/ Work \/ Check \/ Finish \/ Stop
Prerequisite == stage \in {"yes", "work", "check", "done"} => currentVersion
Completion == stage = "done" => (currentVersion /\ checked)
NoFalseSuccess == stage = "failed" => ~checked
========================================================================
