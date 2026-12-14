// CityLife.cs — حياة المدينة برّا الكافيه: سيارات ماشية بالشارع الرئيسي (اتجاهين) ومشاة على الأرصفة.
// بينضاف لحاله من CafeSim. المواقع بإحداثيات Blender (من مشهد City) وبتتحول لـ Unity من علامات الباب/الكاونتر/باب المستودع.
// المشاة برّا الكافيه ما بيدخلوا، فما بيتسجلوا زباين؛ اللي بيدخل الكافيه بس هو الزبون.
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

public class CityLife : MonoBehaviour
{
    public bool traffic = true, pedestrians = true;
    public int maxCars = 12, maxPedestrians = 14;
    public float carSpeed = 8.5f;                 // م/ث
    public Vector2 carGap = new Vector2(2.5f, 6f), pedGap = new Vector2(1.5f, 4f);

    // Blender: الشارع الرئيسي Y -14..-6.2، المسرب القريب (شرق) Y -8.3، البعيد (غرب) Y -11.9، الأرصفة Y -4.75 و Y -15.0
    public const float LaneEastY = -8.3f, LaneWestY = -11.9f, RoadEndX = 66f;
    static readonly float[] Sidewalks = { -4.75f, -15.0f };

    CafeSim sim;
    System.Func<float, float, Vector3> B2U;
    readonly List<GameObject> cars = new List<GameObject>();
    readonly List<GameObject> peds = new List<GameObject>();
    public static CityLife I;

    void Awake() { I = this; }

    IEnumerator Start()
    {
        yield return null;
        sim = CafeSim.I;
        if (!sim || !sim.door || !sim.counter || !sim.backDoor) { Debug.LogWarning("[City] markers missing: run Cafe > Build Scene"); yield break; }
        B2U = Affine(new Vector2(7f, 0.4f), sim.door.position, new Vector2(7f, 12.9f), sim.counter.position, new Vector2(0f, 14.75f), sim.backDoor.position);
        if (B2U == null) yield break;
        // نعبّي الشارع من أول ثانية (مش فاضي لحتى توصل أول سيارة)
        for (int i = 0; i < 4; i++) { SpawnCar(i % 2 == 0, Random.Range(-50f, 50f)); }
        for (int i = 0; i < 8; i++) SpawnPed(Random.Range(-50f, 50f));
        StartCoroutine(CarLoop(true)); StartCoroutine(CarLoop(false)); StartCoroutine(PedLoop());
    }

    public bool Ready => B2U != null;
    public Vector3 Blender(float x, float y) => B2U != null ? B2U(x, y) : Vector3.zero;

    // ---------------------------------------------------------------- سيارات
    IEnumerator CarLoop(bool east)
    {
        yield return new WaitForSeconds(Random.Range(0f, 3f));
        while (true)
        {
            cars.RemoveAll(c => !c);
            if (traffic && cars.Count < maxCars) SpawnCar(east, null);
            yield return new WaitForSeconds(Random.Range(carGap.x, carGap.y));
        }
    }

    void SpawnCar(bool east, float? startX)
    {
        var list = sim.carPrefabs.Where(c => c).ToList();
        if (list.Count == 0) return;
        float y = east ? LaneEastY : LaneWestY, dir = east ? 1 : -1;
        float x0 = startX ?? -dir * RoadEndX;
        Vector3 a = Blender(x0, y), b = Blender(dir * RoadEndX, y);
        var car = MakeCar(list[Random.Range(0, list.Count)], a, b - a, "CityCar");
        StartCoroutine(DriveStraight(car, b, carSpeed * (east ? 1f : 1.08f), true));
    }

    public GameObject MakeCar(GameObject prefab, Vector3 pos, Vector3 forward, string name)
    {
        var root = new GameObject(name);
        pos.y = sim ? sim.floorY : 0; forward.y = 0;
        root.transform.SetPositionAndRotation(pos, Quaternion.LookRotation(forward.sqrMagnitude > 1e-4f ? forward : Vector3.forward));
        var m = Instantiate(prefab, root.transform);
        m.transform.localPosition = Vector3.zero;
        m.transform.localRotation = prefab.transform.localRotation;
        cars.Add(root);   // كل سيارة (حتى سيارة الزبون) بتنحسب: السير بيستنى وراها
        return root;
    }

    IEnumerator DriveStraight(GameObject car, Vector3 to, float speed, bool destroyAtEnd)
    {
        while (car)
        {
            Vector3 p = car.transform.position, d = to - p; d.y = 0;
            if (d.magnitude < 0.2f) break;
            // ما يدخل بسيارة قدّامه بنفس المسرب
            float v = speed;
            foreach (var o in cars)
                if (o && o != car)
                {
                    Vector3 r = o.transform.position - p; r.y = 0;
                    if (Vector3.Dot(r, car.transform.forward) > 0 && Vector3.Dot(r, car.transform.forward) < 7f && Mathf.Abs(Vector3.Dot(r, car.transform.right)) < 1.5f) { v = 0; break; }
                }
            car.transform.position = Vector3.MoveTowards(p, to, v * Time.deltaTime);
            yield return null;
        }
        if (destroyAtEnd && car) Destroy(car);
    }

    /// سيارة زبون: من آخر الشارع، على المسرب القريب، وبتلف لجوّا الموقف. (بيستخدمها CafeSim)
    public IEnumerator DriveIntoBay(GameObject car, Transform bay, float speed)
    {
        Vector3 entry = bay.position - bay.forward * (bay.position - Blender(0, LaneEastY)).ProjectOn(bay.forward).magnitude;
        yield return DrivePath(car, new[] { entry - bay.right * 0.01f, bay.position - bay.forward * 2.5f, bay.position }, speed);
    }

    public IEnumerator DriveOutOfBay(GameObject car, Transform bay, float speed)
    {
        Vector3 entry = bay.position - bay.forward * (bay.position - Blender(0, LaneEastY)).ProjectOn(bay.forward).magnitude;
        yield return DrivePath(car, new[] { bay.position - bay.forward * 3f }, speed * 0.5f, true);   // رجوع لورا
        // يكمّل شرق مع السير
        Vector3 east = Blender(RoadEndX, LaneEastY), dirE = (east - entry); dirE.y = 0;
        yield return DrivePath(car, new[] { entry + dirE.normalized * 3f, east }, speed);
        if (car) Destroy(car);
    }

    public IEnumerator DrivePath(GameObject car, Vector3[] pts, float speed, bool reverse = false)
    {
        foreach (var target in pts)
        {
            while (car)
            {
                Vector3 p = car.transform.position, d = target - p; d.y = 0;
                if (d.magnitude < 0.15f) break;
                var face = reverse ? -d : d;
                car.transform.rotation = Quaternion.RotateTowards(car.transform.rotation, Quaternion.LookRotation(face), 120f * Time.deltaTime);
                float v = Mathf.Min(speed, 1.2f + d.magnitude * 1.5f);   // يبطّئ قبل الوقفة
                car.transform.position = Vector3.MoveTowards(p, new Vector3(target.x, p.y, target.z), v * Time.deltaTime);
                yield return null;
            }
        }
    }

    public Vector3 RoadStartWest() => Blender(-RoadEndX, LaneEastY);

    // ---------------------------------------------------------------- مشاة
    IEnumerator PedLoop()
    {
        while (true)
        {
            peds.RemoveAll(p => !p);
            if (pedestrians && peds.Count < maxPedestrians) SpawnPed(null);
            yield return new WaitForSeconds(Random.Range(pedGap.x, pedGap.y));
        }
    }

    void SpawnPed(float? startX)
    {
        var list = sim.customerPrefabs.Where(c => c).ToList();
        if (list.Count == 0) return;
        float y = Sidewalks[Random.Range(0, Sidewalks.Length)] + Random.Range(-0.3f, 0.3f);
        float dir = Random.value < 0.5f ? 1 : -1, x0 = startX ?? -dir * 58f;
        var go = sim.SpawnAgent(list[Random.Range(0, list.Count)], Blender(x0, y), false);
        go.name = "Pedestrian";
        var w = go.GetComponent<Walker>(); w.speed *= Random.Range(0.85f, 1.15f);
        peds.Add(go);
        StartCoroutine(Walk(go, w, Blender(dir * 58f, y)));
    }

    IEnumerator Walk(GameObject go, Walker w, Vector3 to)
    {
        yield return w.Follow(new[] { to });
        if (go) Destroy(go);
    }

    // نفس حل CafeSceneBuilder: تحويل خطي من 3 نقاط
    static System.Func<float, float, Vector3> Affine(Vector2 b1, Vector3 u1, Vector2 b2, Vector3 u2, Vector2 b3, Vector3 u3)
    {
        float det = b1.x * (b2.y - b3.y) - b1.y * (b2.x - b3.x) + (b2.x * b3.y - b3.x * b2.y);
        if (Mathf.Abs(det) < 1e-4f) return null;
        float[] Solve(float q1, float q2, float q3) => new[] {
            (q1 * (b2.y - b3.y) - b1.y * (q2 - q3) + (q2 * b3.y - q3 * b2.y)) / det,
            (b1.x * (q2 - q3) - q1 * (b2.x - b3.x) + (b2.x * q3 - b3.x * q2)) / det,
            (b1.x * (b2.y * q3 - b3.y * q2) - b1.y * (b2.x * q3 - b3.x * q2) + q1 * (b2.x * b3.y - b3.x * b2.y)) / det };
        var X = Solve(u1.x, u2.x, u3.x); var Z = Solve(u1.z, u2.z, u3.z);
        float y0 = u1.y;
        return (x, y) => new Vector3(X[0] * x + X[1] * y + X[2], y0, Z[0] * x + Z[1] * y + Z[2]);
    }
}

static class CityVec
{
    public static Vector3 ProjectOn(this Vector3 v, Vector3 n) { v.y = 0; n.y = 0; return Vector3.Project(v, n); }
}
