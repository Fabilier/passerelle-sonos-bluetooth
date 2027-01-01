-- Passerelle Sonos : ne pas memoriser ni reappliquer un volume sur l'entree Bluetooth.
-- (Doit etre ici : en propriete de noeud, "false" serait lu comme du texte et ignore.)
table.insert(stream_defaults.rules, {
  matches = { { { "node.name", "matches", "bluez_input.*" } } },
  apply_properties = { ["state.restore-props"] = false },
})
