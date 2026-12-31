# Quartus flow for person_cnn_top_synth (Cyclone IV E EP4CE6E22C8)
# Run from synthesis_ready/: quartus_sh --flow compile person_cnn
project_open person_cnn
execute_flow -compile
project_close
