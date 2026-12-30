package checks;
import orders.Dispatch;
public class DispatchTest {
    public void testBoundary() {
        assert Dispatch.deliveryOverdue(61);
    }
}
