"""Exact geometric second moments for rotationally symmetric native solids."""
from sketch import Q, dot


def axial(center, axis, volume, radial_moment, axial_moment):
    squared=dot(axis,axis)
    central=[[radial_moment*int(i==j)+(axial_moment-radial_moment)*axis[i]*axis[j]/squared
              for j in range(3)] for i in range(3)]
    global_moment=[[central[i][j]+volume*center[i]*center[j] for j in range(3)] for i in range(3)]
    def inertia(tensor):
        trace=sum(tensor[i][i] for i in range(3))
        return [[(trace if i==j else Q(0))-tensor[i][j] for j in range(3)] for i in range(3)]
    def wrap(tensor): return [[{'piFactor':value} for value in row] for row in tensor]
    return {'secondMoment':wrap(global_moment),'centralSecondMoment':wrap(central),
            'inertiaTensor':wrap(inertia(global_moment)),'centralInertiaTensor':wrap(inertia(central)),
            'momentUnits':'mm^5','momentReference':'world axes; noncentral tensors about world origin'}


def from_local_moments(origin, axes, volume, first_moment, second_moment):
    """Place exact local moments and derive central tensors in world axes.

    axes contains the three local basis vectors in world coordinates. First
    moments have units mm^4, second moments mm^5, and volume mm^3.
    """
    from exact_expr import add, multiply, divide

    first = [add(*(multiply(axes[local][world], first_moment[local])
                   for local in range(3))) for world in range(3)]
    centroid = [add(origin[world], divide(first[world], volume)) for world in range(3)]
    relative_second = [
        [add(*(multiply(axes[a][i], axes[b][j], second_moment[a][b])
               for a in range(3) for b in range(3))) for j in range(3)]
        for i in range(3)]
    second = [
        [add(relative_second[i][j], multiply(origin[i], first[j]),
             multiply(origin[j], first[i]), multiply(volume, origin[i], origin[j]))
         for j in range(3)] for i in range(3)]
    central = [
        [add(relative_second[i][j], multiply(-1, divide(multiply(first[i], first[j]), volume)))
         for j in range(3)] for i in range(3)]

    def inertia(tensor):
        return [[add(*(tensor[k][k] for k in range(3) if k != i)) if i == j
                 else multiply(-1, tensor[i][j]) for j in range(3)] for i in range(3)]

    return {'centroid': centroid, 'secondMoment': second, 'centralSecondMoment': central,
            'inertiaTensor': inertia(second), 'centralInertiaTensor': inertia(central),
            'momentUnits': 'mm^5',
            'momentReference': 'world axes; noncentral tensors about world origin'}
