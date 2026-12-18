public with sharing class GoodAccountService {
    public static void process(List<Account> accounts) {
        Map<Id, List<Contact>> byAcc = new Map<Id, List<Contact>>();
        for (Contact c : [SELECT Id, AccountId FROM Contact WHERE AccountId IN :accounts WITH USER_MODE]) {
            if (!byAcc.containsKey(c.AccountId)) { byAcc.put(c.AccountId, new List<Contact>()); }
            byAcc.get(c.AccountId).add(c);
        }
        update accounts;
    }
}
