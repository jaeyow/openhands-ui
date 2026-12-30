# Agents get no GitHub credentials; the factory pushes

Agents work in a local clone and commit locally. Only factory code holds a fine-grained token limited to the product repository, and only it pushes branches and opens the draft pull request. A confused or hijacked agent cannot push, delete, or reach other repositories. The cost is that the factory must hand agents any GitHub information they need.
