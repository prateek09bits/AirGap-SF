public class BadAccountService {
    @future
    public static void syncLater(Id accId) {
        System.debug('syncing ' + accId);
    }

    public static void process(List<Account> accounts, String userInput) {
        for (Account a : accounts) {
            List<Contact> cs = [SELECT Id FROM Contact WHERE AccountId = :a.Id];
            a.Description = 'x';
            update a;
        }
        String q = 'SELECT Id FROM Account WHERE Name = \'' + userInput + '\'';
        List<Account> found = Database.query(q);
        Id fixed = '001000000000001AAA';
        String apiKey = 'abcdef123456';
        try {
            insert new Account(Name = 'A');
        } catch (Exception e) {
        }
        // for (Account z : accounts) { [SELECT Id FROM Account]; }  <- comment, must NOT be flagged
    }
}
