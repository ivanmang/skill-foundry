### 1. A5 Hardware pipelines
### 1.1. cube pipelines
PIPE_MTE2: transfer data from Global Memory(GM) to L1 buffer
PIPE_MTE1: transfer data from L1 to L0A or L0B
PIPE_M: cube matrix multiplication(mmad) pipeline
PIPE_FIX: transfer data from L0C buffer to GM or UB
PIPE_S: scalar pipeline

### 1.2. vector pipelines
PIPE_MTE2: transfer data from Global Memory(GM) to UB buffer
PIPE_V: vector computation pipeline
PIPE_MTE3: transfer data from UB to cube L1 buffer or Global Memory
PIPE_S: scalar pipeline

### 2. A5 internal synchronization
set_flag and wait_flag are a pair of instructions.

set_flag(pipe_src, pipe_dst, event_id);
wat_flag(pipe_src, pipe_dst, event_id);

which means pipe_dst will be triggered when pipe_src set the flag, otherwise, pipe_dst will be wait there
pipe_src and pipe_dst should not be PIPE_ALL, othwise an exception will be raised.  Ech pipe_src and pipe_dst pair has an event ID ranging from 0 to 7.


### 3. A5 intra-block synchronization
For mix-mode block, it will be launched to 1 cubecore and 2 vectorcore. Cube core has 32 ID and each vectorcore has 16 ID, 
the ID mapping rule among 3 cores are shown below:
- ID 0-15 of set_intra_block operation launched by vector0 will be mapped to ID0~15 in cubecore.
- ID 0-15 of set_intra_block operation launched by vector1 will be mapped to ID16~31 in cubecore.
- ID 0-15 of set_intra_block operation launched by cubecore will be mapped to ID0~15 in vector0.
- ID 16-31 of set_intra_block operation launched by cubecore will be mapped to ID0~15 in vector1.
And each ID is a 4-bit counter, counter of each sync ID of certain core can either be incremented by set_intra_block operation from the other core, or be decremented by wait_intra_block operation of its own.


For set_intra_block operation, it will increase the corresponding counter of the other core by 1, and won't block further instructions in the same pipeline.
for wait_intra_block operation, it will stall pipeline if counter of corresponding ID is zero, until this ID is set by the other core, otherwise if the counter is non-zero, it will decremnt the ID's counter by 1.

usage:
- set_intra_block(pipe, event_id);
- wait_intra_block(pipe, event_id);
 


