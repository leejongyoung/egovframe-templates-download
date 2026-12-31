import java.time.Duration;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import org.egovframe.cloud.reservechecksevice.ReserveCheckSeviceApplication;
import org.egovframe.cloud.reservechecksevice.domain.Reserve;
import org.egovframe.cloud.reservechecksevice.domain.ReserveRepository;
import org.springframework.boot.SpringApplication;

public class CheckReservation {
    private static final Duration TIMEOUT = Duration.ofSeconds(15);

    private static Map<String, Integer> at(ReserveRepository reservations, LocalDateTime point) {
        return reservations.findAllByReserveDate(51L, point, point)
                .collectMap(Reserve::getReserveId, Reserve::getReserveQty).block(TIMEOUT);
    }

    public static void main(String[] args) {
        try (var app = SpringApplication.run(ReserveCheckSeviceApplication.class, args)) {
            var reservations = app.getBean(ReserveRepository.class);
            var first = reservations.findById("first").block(TIMEOUT);
            var start = LocalDateTime.of(2027, 1, 11, 9, 0);
            var end = start.plusHours(2);
            var both = Map.of("first", 2, "last", 1);
            if (first == null || !"approve".equals(first.getReserveStatusId())
                    || !"교육 신청".equals(first.getReservePurposeContent())
                    || !at(reservations, start).equals(both) || !at(reservations, end).equals(both)
                    || !at(reservations, start.minusSeconds(1)).isEmpty() || !at(reservations, end.plusSeconds(1)).isEmpty()) {
                throw new AssertionError("Reservation date overlap or persisted approval did not match");
            }
            var allowed = List.of("approve");
            var changed = reservations.updateStatusIfCurrentStatusIn("first", allowed, "cancel").block(TIMEOUT);
            var repeated = reservations.updateStatusIfCurrentStatusIn("first", allowed, "cancel").block(TIMEOUT);
            if (!Long.valueOf(1).equals(changed) || !Long.valueOf(0).equals(repeated)
                    || !at(reservations, start).equals(Map.of("last", 1))) {
                throw new AssertionError("Conditional cancellation or cancelled record filtering failed");
            }
            System.out.println("RESERVE: R2DBC readback, inclusive time boundaries, conditional update 1 then 0 and cancel filter verified");
        }
    }
}
