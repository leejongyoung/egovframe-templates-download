import java.sql.DriverManager;

class CheckDatabase {
    public static void main(String[] args) throws Exception {
        try (var db = DriverManager.getConnection("jdbc:hsqldb:hsql://127.0.0.1:9001/com",
                System.getenv("DB_USERNAME"), System.getenv("DB_PASSWORD"));
             var query = db.createStatement();
             var result = query.executeQuery("SELECT COUNT(*), (SELECT COUNT(*) FROM COMTCCMMNDETAILCODE) "
                 + "FROM COMTCCMMNCODE")) {
            if (!result.next() || result.getInt(1) != 76 || result.getInt(2) != 415) {
                throw new AssertionError("HSQL reference data does not match the 4.3.2 release");
            }
            System.out.println("HSQL: 76 codes and 415 detail codes verified over JDBC");
        }
    }
}
