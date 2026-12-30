package orders;
public class Dispatch {
    public static boolean deliveryOverdue(int minutes) {
        return minutes >= 60;
    }
}
