# Shortest-Path Algorithm Research

## Recommendation for non-negative edge weights
Dijkstra's algorithm is suitable for finding shortest paths in a weighted graph with non-negative edge weights. It finds the shortest path from a given source node to every other node and can terminate early when only a specific destination is needed.

Source: https://en.wikipedia.org/?curid=45809

## Limitation with negative edge weights
Dijkstra's algorithm can produce incorrect results when negative-weight edges are present. For example, in a directed graph with edges s -> a (weight 2), s -> b (weight 5), and b -> a (weight -10), Dijkstra finalizes the distance to a as 2, but the path s -> b -> a has total weight 5 + (-10) = -5, which is shorter.

Source: https://en.wikipedia.org/?curid=45809

## Suitable alternative for negative edge weights
For graphs that may contain negative edge weights, the Bellman-Ford algorithm is a suitable alternative, provided the graph contains no negative cycle reachable from the source vertex. If a reachable negative cycle exists, no shortest path can be found because the path weight can be lowered by traversing the cycle repeatedly.

Source: https://en.wikipedia.org/?curid=45809

## Assumptions and limitations
- The recommendation assumes the graph has non-negative edge weights, as stated in the task.
- The negative-edge limitation is based on the Wikipedia article on Dijkstra's algorithm.
- The Bellman-Ford alternative is supported for graphs without a reachable negative cycle; the article notes that a reachable negative cycle means no shortest path can be found.
- No negative cycles are assumed in the original graph.

## Evidence

- **C1** (line 4) → S1
  - Quote: Dijkstra's algorithm finds the shortest path from a given source node to every other node. [ 7 ] : 196–206 It can be used to find the shortest path to a specific destination node, by terminating the algorithm after determining the shortest path to that node.
  - Conditions: The source states this for weighted graphs and describes early termination for a specific destination; the non-negative edge-weight condition is stated elsewhere in the same article.
- **C2** (line 9) → S2
  - Quote: Since Dijkstra's algorithm uses a greedy strategy, it selects vertex a first, as its tentative distance of 2 is smaller than that of vertex b, which is 5. The algorithm therefore considers the shortest distance to a to be finalized at 2. However, the path s → b → a has a total weight of 5 + ( − 10 ) = − 5 , which is shorter. Thus, Dijkstra's algorithm produces an incorrect result when negative-weight edges are present.
  - Conditions: The example is from the Wikipedia article and applies to directed graphs with negative-weight edges.
- **C3** (line 14) → S2
  - Quote: Unlike Dijkstra's algorithm, the Bellman–Ford algorithm can be used on graphs with negative edge weights, as long as the graph contains no negative cycle reachable from the source vertex s . The presence of such cycles means that no shortest path can be found, since the label becomes lower each time the cycle is traversed.
  - Conditions: The source notes that this assumes a path is allowed to repeat vertices; in graph theory that is normally not allowed, while in theoretical computer science it often is.

- S1: <https://en.wikipedia.org/?curid=45809>; event: `event-3`; origin: `public_web_fetch`; partial text; full source unverified
- S2: <https://en.wikipedia.org/?curid=45809>; event: `event-4`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
