#!/bin/bash
# Rendert jede Ansicht im echten Chrome (headless) und prüft auf erwarteten Inhalt und JS-Fehler.
S=${TMPDIR:-/tmp}/al-smoke; mkdir -p "$S"; fail=0
declare -A EXP=(
 [command]="Sicherheitsstatus" [live]="Simulationen" [red]="Red Team · Agenten" [blue]="Blue Team · Agenten"
 [white]="Deterministische Kontrollen" [agents]="Neuer Agent" [models]="Ollama-Modelle" [tools]="Werkzeug-Katalog"
 [repos]="Repository hinzufügen" [sandbox]="Host-Firewall" [security]="Selbst-Audit" [scenario]="Szenario-Vorlagen" [events]="Ereignis-Zeitleiste"
 [analytics]="Simulation auswerten" [audit]="INTAKT" [settings]="Funktionsstatus")
for r in "${!EXP[@]}"; do
  out=$(google-chrome --headless=new --disable-gpu --no-first-run --user-data-dir="$S/p" --virtual-time-budget=8000 \
        --enable-logging=stderr --v=0 --dump-dom "http://127.0.0.1:8900/#/$r" 2>"$S/err-$r")
  if grep -q "${EXP[$r]}" <<<"$out" && ! grep -q "nicht erreichbar" <<<"$out" \
     && ! grep -qE "Uncaught|TypeError|ReferenceError" "$S/err-$r"; then echo "  ✔ $r"
  else echo "  ✘ $r"; grep -E "Uncaught|Error" "$S/err-$r" | head -3; fail=1; fi
done
exit $fail
