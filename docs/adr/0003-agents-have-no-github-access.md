# Agents get no GitHub credentials; the factory pushes

Agents work in a local clone and commit locally. Only factory code holds one fine-grained token for the Owner's GitHub account (ADR 0007), and only it pushes branches and opens the draft pull request. A confused or hijacked agent cannot push, delete, or reach any repository, because it never sees the token. The cost is that the factory must hand agents any GitHub information they need.
