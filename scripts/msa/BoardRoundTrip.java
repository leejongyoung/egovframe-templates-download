import java.math.BigDecimal;
import java.util.List;
import java.util.Objects;
import javax.sql.DataSource;

import org.egovframe.cloud.boardservice.BoardServiceApplication;
import org.egovframe.cloud.boardservice.api.board.dto.BoardResponseDto;
import org.egovframe.cloud.boardservice.api.board.dto.BoardSaveRequestDto;
import org.egovframe.cloud.boardservice.api.board.dto.BoardUpdateRequestDto;
import org.egovframe.cloud.boardservice.service.board.BoardService;
import org.egovframe.cloud.common.dto.RequestDto;
import org.egovframe.cloud.common.exception.EntityNotFoundException;
import org.springframework.boot.SpringApplication;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

public class BoardRoundTrip {
    private static void check(boolean expected, String message) {
        if (!expected) throw new AssertionError(message);
    }

    private static BoardSaveRequestDto create(String name) {
        return new BoardSaveRequestDto(name, "notice", 20, 10, 10, 3, false, true, false, true, 2, new BigDecimal("1048576"));
    }

    private static BoardUpdateRequestDto change(String name) {
        return new BoardUpdateRequestDto(name, "notice", 30, 15, 5, 2, false, true, true, true, 3, new BigDecimal("2097152"));
    }

    private static void verifyPages(BoardService boards, List<Integer> ids) {
        var request = RequestDto.builder().keywordType("boardName").keyword("공지").build();
        var page = boards.findPage(request, PageRequest.of(0, 2, Sort.by("board_no")));
        check(page.getTotalElements() == 3 && page.getTotalPages() == 2, "filtered board count");
        check(page.getContent().stream().map(row -> row.getBoardNo()).toList().equals(ids.subList(0, 2)), "first page");
        check(page.getContent().stream().allMatch(row -> "안내형".equals(row.getSkinTypeCodeName())
                && Boolean.FALSE.equals(row.getIsPosts())), "code join and empty post list");
        var last = boards.findPage(request, page.nextPageable());
        check(last.isLast() && last.getNumberOfElements() == 1
                && last.getContent().get(0).getBoardNo().equals(ids.get(2)), "last page");
    }

    public static void main(String[] args) throws Exception {
        try (var app = SpringApplication.run(BoardServiceApplication.class, args)) {
            check("board-mysql-verify".equals(app.getEnvironment().getProperty("egov.message")), "remote profile");
            var source = app.getBean(DataSource.class);
            try (var conn = source.getConnection()) {
                var meta = conn.getMetaData();
                check(meta.getDatabaseProductName().equals("MySQL") && meta.getDatabaseProductVersion().startsWith("8.4.")
                        && "msaportal".equals(conn.getCatalog()), "expected MySQL 8.4 / msaportal");
            }
            var sql = new JdbcTemplate(source);
            var service = app.getBean(BoardService.class);
            check(Objects.equals(0, sql.queryForObject("SELECT COUNT(*) FROM board", Integer.class)), "fresh schema");
            sql.update("INSERT INTO code(code_id, parent_code_id, code_name) VALUES(?, ?, ?)", "notice", "skin_type_code", "안내형");
            var first = service.save(create("공지 하나")).getBoardNo();
            var other = service.save(create("일반 글")).getBoardNo();
            var second = service.save(create("공지 둘")).getBoardNo();
            var third = service.save(create("공지 셋")).getBoardNo();
            verifyPages(service, List.of(first, second, third));
            System.out.println("BOARD: MySQL 8.4; QueryDSL filtered pages 2+1 and joined skin names verified");

            var tx = new TransactionTemplate(app.getBean(PlatformTransactionManager.class));
            tx.executeWithoutResult(status -> {
                service.update(first, change("취소 예정"));
                check("취소 예정".equals(service.findById(first).getBoardName()), "transactional read");
                status.setRollbackOnly();
            });
            check("공지 하나".equals(service.findById(first).getBoardName()), "rollback");
            service.update(first, change("공지 수정"));
            var updated = service.findById(first);
            check("공지 수정".equals(updated.getBoardName()) && updated.getCommentUseAt()
                    && updated.getUploadLimitSize().intValueExact() == 2097152, "committed update");
            check("공지 수정".equals(sql.queryForObject("SELECT board_name FROM board WHERE board_no=?", String.class, first)), "JDBC read");
            service.delete(other);
            try {
                service.findById(other);
                throw new AssertionError("deleted board remained visible");
            } catch (EntityNotFoundException expected) {
                check(service.findAllByBoardNos(List.of(third, other, first)).stream().map(BoardResponseDto::getBoardNo)
                        .toList().equals(List.of(first, third)), "bulk lookup after deletion");
            }
            System.out.println("BOARD: create, detail, rollback, update, delete and missing ID verified");
        }
    }
}
