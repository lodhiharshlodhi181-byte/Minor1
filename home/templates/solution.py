
def solve():
    n, m = map(int, input().split())

    grid = []
    for _ in range(n):
        row = ''.join(input().split())
        grid.append(row)

    # Identify horizontal and vertical rods
    horizontal_rods = [
        r for r in range(n)
        if all(grid[r][c] != '.' for c in range(m))
        and 'R' in grid[r]
    ]

    vertical_rods = [
        c for c in range(m)
        if all(grid[r][c] != '.' for r in range(n))
        and any(grid[r][c] == 'R' for r in range(n))
    ]

    # Find cable-rod intersections
    is_cross = [[False] * m for _ in range(n)]

    for c in vertical_rods:
        for r in range(n):
            if 0 < c < m - 1:
                if grid[r][c - 1] == 'C' and grid[r][c + 1] == 'C':
                    is_cross[r][c] = True

    for r in horizontal_rods:
        for c in range(m):
            if 0 < r < n - 1:
                if grid[r - 1][c] == 'C' and grid[r + 1][c] == 'C':
                    is_cross[r][c] = True

    # Identify cable cells
    cable = [[False] * m for _ in range(n)]

    for r in range(n):
        for c in range(m):
            if grid[r][c] == 'C' or is_cross[r][c]:
                cable[r][c] = True

    # Build cable adjacency
    directions = [(-1, 0), (0, 1), (1, 0), (0, -1)]

    adj = [[] for _ in range(n * m)]

    for r in range(n):
        for c in range(m):
            if not cable[r][c]:
                continue

            u = r * m + c

            for dr, dc in directions:
                nr, nc = r + dr, c + dc

                if (0 <= nr < n and 0 <= nc < m
                        and cable[nr][nc]):
                    adj[u].append(nr * m + nc)

    # Find cable starting endpoint
    start = -1

    for u in range(n * m):
        if cable[u // m][u % m] and len(adj[u]) == 1:
            start = u
            break

    if start == -1:
        print(0)
        return

    # Trace the complete cable
    visited = [False] * (n * m)

    sum_h = [0] * n
    sum_v = [0] * m

    curr = start
    prev = -1

    visited[curr] = True

    while True:
        r = curr // m
        c = curr % m

        next_cell = -1

        for nb in adj[curr]:
            if nb != prev and not visited[nb]:
                next_cell = nb
                break

        # Process intersection
        if is_cross[r][c] and prev != -1:
            pr = prev // m
            pc = prev % m

            sign = 1 if grid[r][c] == 'C' else -1

            if pr == r:
                # Vertical rod
                sum_v[c] += (1 if pc < c else -1) * sign
            else:
                # Horizontal rod
                sum_h[r] += (1 if pr < r else -1) * sign

        if next_cell == -1:
            break

        prev = curr
        curr = next_cell
        visited[curr] = True

    # Calculate minimum switches
    answer = 0

    for r in horizontal_rods:
        answer += abs(sum_h[r]) // 2

    for c in vertical_rods:
        answer += abs(sum_v[c]) // 2

    print(answer)


if __name__ == "__main__":
    solve()
