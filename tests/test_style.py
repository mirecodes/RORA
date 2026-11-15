import numpy as np

from functions.visualize import style


def test_vector_scale_follows_the_running_params():
    verts = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])
    style.set_vector_scale({"length_factor": 1.0, "thickness_factor": 1.0})
    base = style.arrow_params(verts)
    style.set_vector_scale({"length_factor": 2.0, "thickness_factor": 1.0})
    assert np.isclose(style.arrow_params(verts)[0], 2 * base[0])
    style.set_vector_scale(None)  # back to the yml values


def test_unselected_arrow_fades_in_toward_the_tip_and_has_an_outline():
    from vtkmodules.vtkRenderingCore import vtkCamera
    n = np.array([0.0, 0.0, 1.0])
    arrow, outline = style.state_arrow([1, 2, 3], n, "None", vtkCamera())
    alpha = arrow.pointdata["PointsRGBA"][:, 3]
    t = arrow.coordinates @ n
    assert alpha[t.argmax()] > alpha[t.argmin()]
    assert not outline.actor.GetPickable() and outline.actor.GetPosition() == (1, 2, 3)
    arrow, outline = style.state_arrow([0, 0, 0], n, "Revolute", vtkCamera())
    assert "PointsRGBA" not in arrow.pointdata.keys() and outline.color().tolist() != list(style.OUTLINE)


if __name__ == "__main__":
    for _name, _fn in list(globals().items()):
        if _name.startswith("test_") and callable(_fn):
            _fn()
    print("ok")
