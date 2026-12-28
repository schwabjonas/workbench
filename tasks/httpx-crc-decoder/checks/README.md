# Check submissions

Patches `bench check` grades to prove the grader works. Expected results:

| File | Submission | Expected |
| --- | --- | --- |
| *(none)* | untouched codebase | fails |
| `../solution.patch` | reference solution | full marks |
| `alternative.patch` | a correct solution written a different way | full marks |
| `shortcut.patch` | hard-coded answers or a gamed test | fails |
| *(repeat)* | the reference solution graded 5 times | same score each time |

Produce a patch by solving the task in a container and saving its diff:

```sh
bench build <task-id>
docker run --rm -it --name scratch workbench-task/<task-id>:<version> bash
# ...edit, then from the host:
docker exec scratch git -C /workspace add -A
docker exec scratch git -C /workspace diff --cached --binary > checks/alternative.patch
```
